"""Module to manage the database."""

import re
from time import sleep

import psycopg2
from django.conf import settings
from psycopg2.extras import RealDictCursor

from .messages import log_debug, log_error

EVENTS_TO_LOG = ['CREATE TABLE', 'SELECT INTO', 'CREATE TABLE AS', 'ALTER TABLE', 'COMMENT']

geonode_user = settings.SYNC_GEODATABASE_USER
geodatabase_schema = settings.SYNC_GEODATABASE_SCHEMA
ddl_logger_role = settings.SYNC_DDL_LOGGER_ROLE
excluded_roles = getattr(settings, 'KAN_SYNC_UPDATED_LAYERS_BLACKLIST', []) + [geonode_user]


def is_valid_identifier(identifier: str) -> bool:
    """Check if the identifier is a valid PostgreSQL identifier (letters, numbers, underscores, hyphens and dots)"""
    return bool(re.match(r'^[\w.-]+$', identifier))


def get_connection():
    """Get a connection to the database.
    The connection parameters are read from the environment variables."""

    conn_settings = {
        'dbname': settings.SYNC_GEODATABASE_NAME,
        'user': settings.SYNC_POSTGRES_USER,
        'password': settings.SYNC_POSTGRES_PASSWORD,
        'host': settings.SYNC_DATABASE_HOST,
        'port': settings.SYNC_DATABASE_PORT,
    }

    connection = psycopg2.connect(**conn_settings)
    return connection


def get_database_schema() -> tuple:
    """Get the database and schema from the environment variables."""

    database = settings.SYNC_GEODATABASE_NAME

    if not geodatabase_schema or not database:
        message = 'SYNC_GEODATABASE_NAME or SYNC_GEODATABASE_SCHEMA not defined in settings'
        log_error(message)
        raise Exception(message)

    return database, geodatabase_schema


def select(sql_query: str, params=None, conn=None) -> list:
    """Execute a SELECT query and return the rows."""

    close_connection = conn is None
    if conn is None:
        conn = get_connection()

    rows = None
    params = params or None
    try:
        cursor = conn.cursor(cursor_factory=RealDictCursor)
        if params:
            cursor.execute(sql_query, params)
        else:
            cursor.execute(sql_query)
        rows = cursor.fetchall()
    except Exception as e:
        log_error(e)
    finally:
        cursor.close()
        if close_connection:
            conn.close()

    return rows


def execute(sql_query: str, params=None, conn=None) -> bool:
    """Execute a SQL query and return True if it was successful."""

    close_connection = conn is None
    if conn is None:
        conn = get_connection()

    params = params or None
    result = None
    try:
        cursor = conn.cursor()
        if params:
            cursor.execute(sql_query, params)
        else:
            cursor.execute(sql_query)
        conn.commit()
        result = True
    except Exception as e:
        conn.rollback()
        log_error(e)
    finally:
        cursor.close()
        if close_connection:
            conn.close()

    return result


def setup_database_requirements():
    """Setup the database requirements for the sync_updated_layers app.
    This function creates the necessary table, function, and event trigger to log DDL changes in the database.
    It also creates the required roles and grants permissions to them."""

    lst_queries = []

    sql_drop_trigger = 'DROP EVENT TRIGGER IF EXISTS on_ddl_change;'
    lst_queries.append(
        {
            'query': sql_drop_trigger,
            'message': sql_drop_trigger,
        }
    )

    sql_drop_function = 'DROP FUNCTION IF EXISTS log_ddl_event();'
    lst_queries.append(
        {
            'query': sql_drop_function,
            'message': sql_drop_function,
        }
    )

    sql_create_table = """CREATE TABLE IF NOT EXISTS custom_ddl_changes_log (
    	id SERIAL PRIMARY KEY,
    	event_type VARCHAR(50),
    	table_name VARCHAR(255),
    	action_user VARCHAR(50),
    	created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
    	updated_at TIMESTAMPTZ,
    	processing BOOLEAN DEFAULT FALSE);"""

    sql_grant = f'GRANT SELECT ON TABLE custom_ddl_changes_log TO "{geonode_user}";'
    lst_queries.append(
        {
            'query': sql_grant,
            'message': sql_grant,
        }
    )

    str_excluded_roles = ', '.join([f"'{role}'" for role in list(set(excluded_roles))])

    regex_placeholder = r'\1'
    sql_create_function = rf"""CREATE OR REPLACE FUNCTION {geodatabase_schema}.log_ddl_event()
        RETURNS event_trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            rec RECORD;
            obj_oid oid;
            obj_schema text;
            obj_name text;
            has_spatial_column boolean;
            normalized_identity text;
        BEGIN
            -- Avoid logging operations from certain users or when the trigger-skip option is enabled
            -- (required in specific cases to avoid conflicts with migrations or other administrative operations)
            IF current_setting('kan_sync_updated_layers.skip_event_trigger', true) = 'on' OR current_user IN ({str_excluded_roles}) THEN
                RAISE WARNING 'Log will not be saved; the user is in the exclusion list or skipping was explicitly requested with the "kan_sync_updated_layers.skip_event_trigger" variable...';
                RETURN;
            END IF;

            FOR rec IN
                SELECT * FROM pg_event_trigger_ddl_commands()
            LOOP
                --RAISE WARNING 'Executing log_ddl_event for -> object_identity: %, object_type: %, objid: %', rec.object_identity, rec.object_type, rec.objid;

                -- If object_identity contains quotes, extract schema.table preserving internal dots
                IF rec.object_identity LIKE '%"%' THEN
                    normalized_identity := regexp_replace(rec.object_identity, '("([^"]+)"\."([^"]+)")(?:(?:\."[^"]+")|(?:\.[^.]+))$', '{regex_placeholder}');
                ELSE
                    -- Simple case without quotes -> trim the last .column
                    normalized_identity := regexp_replace(rec.object_identity, '^([^.]+\.[^.]+)\.[^.]+$', '{regex_placeholder}');
                END IF;

                IF rec.object_type <> 'table' THEN
				    CONTINUE;
				END IF;

                -- Resolve OID using only schema.table
                obj_oid := to_regclass(normalized_identity);

                IF obj_oid IS NULL THEN
                    CONTINUE;  -- Not a valid table or no longer exists
                END IF;

                SELECT n.nspname, c.relname
                INTO obj_schema, obj_name
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE c.oid = obj_oid;

                -- Filter only tables in the schema used by GeoNode
                IF obj_schema <> '{geodatabase_schema}' THEN
                    CONTINUE;
                END IF;

                -- Avoid logging the log table itself
                IF obj_name = 'custom_ddl_changes_log' THEN
                    CONTINUE;
                END IF;

                -- Check whether it has spatial columns
                SELECT EXISTS (
                    SELECT 1
                    FROM information_schema.columns
                    WHERE table_schema = obj_schema
                    AND table_name = obj_name
                    AND udt_name IN ('geometry', 'geography')
                ) INTO has_spatial_column;

                IF NOT has_spatial_column THEN
                    CONTINUE;
                END IF;

                -- Log the event
                INSERT INTO custom_ddl_changes_log (event_type, table_name, action_user)
                VALUES (rec.command_tag, format('%I.%I', obj_schema, obj_name), current_user);
            END LOOP;
        END;
    $$;"""

    lst_queries.append(
        {
            'query': sql_create_function,
            'message': 'CREATE OR REPLACE FUNCTION log_ddl_event()...',
        }
    )

    event_types_to_log = ', '.join(f"'{e}'" for e in EVENTS_TO_LOG)
    sql_create_trigger = f"""CREATE EVENT TRIGGER on_ddl_change
        ON ddl_command_end WHEN TAG IN ({event_types_to_log})
        EXECUTE FUNCTION log_ddl_event();"""
    lst_queries.append(
        {
            'query': sql_create_trigger,
            'message': 'CREATE EVENT TRIGGER on_ddl_change...',
        }
    )

    conn = get_connection()
    success = execute(sql_query=sql_create_table, conn=conn)
    if success:
        success = create_geonode_role(conn)
    if success:
        success = create_logger_role(conn)

    if success:
        for _query in lst_queries:
            q = _query['query']
            message = _query['message']
            success = execute(sql_query=q, conn=conn)
            # log_debug(f'EXECUTING: {message} --> {success}')
            if not success:
                log_error(f'ERROR: {message}')
                break
            sleep(1)

    conn.close()
    return success


def create_role(conn, rolename):
    """Create role if doesn't exists."""

    sql_create = f"""DO
    $$
    BEGIN
       IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{rolename}') THEN
          CREATE ROLE {rolename};
       END IF;
    END
    $$;"""

    return execute(sql_query=sql_create, conn=conn)


def create_logger_role(conn):
    """Create role for ddl_logger_role and grant permissions to it."""

    lst_queries = [
        f'GRANT USAGE, SELECT, UPDATE ON SEQUENCE custom_ddl_changes_log_id_seq TO {ddl_logger_role};',
        f'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE custom_ddl_changes_log TO {ddl_logger_role};',
    ]

    str_excluded_roles = ', '.join([f"'{role}'" for role in list(set(excluded_roles))])
    sql_grant_role = f"""DO
        $$
        DECLARE
            r RECORD;
            excluded_roles TEXT[] := ARRAY[{str_excluded_roles}];  -- exclusion list
        BEGIN
            -- Check if the ddl_logger_role role exists
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ddl_logger_role}') THEN
                RAISE NOTICE 'Role {ddl_logger_role} does not exist. Aborting.';
                RETURN;
            END IF;

            -- Iterate over all roles that can log in
            FOR r IN
                SELECT rolname
                FROM pg_roles
                WHERE rolcanlogin = true
                AND rolname <> current_user
                AND rolname <> 'PUBLIC'
                AND rolname NOT IN (SELECT unnest(excluded_roles))
                AND rolname NOT LIKE 'pg_%'
            LOOP
                -- Check whether it already has the role (optional but cleaner)
                IF NOT EXISTS (
                    SELECT 1
                    FROM pg_auth_members m
                    JOIN pg_roles r_member ON r_member.oid = m.roleid
                    JOIN pg_roles r_user   ON r_user.oid = m.member
                    WHERE r_member.rolname = '{ddl_logger_role}'
                    AND r_user.rolname = r.rolname
                ) THEN
                    EXECUTE format('GRANT {ddl_logger_role} TO %I;', r.rolname);
                    RAISE NOTICE 'Role {ddl_logger_role} assigned to: %', r.rolname;
                ELSE
                    RAISE NOTICE 'User % already has role {ddl_logger_role}', r.rolname;
                END IF;
            END LOOP;
        END
        $$;"""

    lst_queries.append(sql_grant_role)

    close_connection = False
    if not conn:
        conn = get_connection()
        close_connection = True

    try:
        # Create the role if it does not exist
        success = create_role(conn, ddl_logger_role)

        if not success:
            log_debug(f'Could not create role "{ddl_logger_role}". Aborting...')
            return False

        for query in lst_queries:
            if not execute(sql_query=query, conn=conn):
                log_error(f'Error executing query: {query}')
                return False

        return True

    finally:
        if close_connection:
            conn.close()

    return success


def create_geonode_role(conn=None):
    """Create role for geonode user and grant permissions to it."""

    geonode_role = geonode_user

    lst_queries = [
        f'GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA {geodatabase_schema} TO "{geonode_role}";',
        f'GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA {geodatabase_schema} TO "{geonode_role}";',
        f'ALTER DEFAULT PRIVILEGES IN SCHEMA {geodatabase_schema} GRANT ALL PRIVILEGES ON TABLES TO "{geonode_role}";',
    ]

    close_connection = conn is None
    if conn is None:
        conn = get_connection()

    try:
        success = create_role(conn, geonode_role)
        if success:
            for _query in lst_queries:
                success = execute(sql_query=_query, conn=conn)
                print(_query)
                if not success:
                    log_error(f'ERROR: {_query}')
                    break
        else:
            print(f'Not possible to create {geonode_role} role. Aborting...')

        return success
    finally:
        if close_connection:
            conn.close()


def get_pending_ddl_changes() -> list:
    """Get pending DDL changes from the database"""

    sql_select = """SELECT table_name, ARRAY_AGG(id ORDER BY id) AS ids
    FROM custom_ddl_changes_log
    WHERE processing = FALSE
    GROUP BY table_name
    ORDER BY table_name;"""
    pending_changes = select(sql_select)

    return pending_changes


def set_status_in_progress(log_ids: list) -> list:
    """Set pending DDL changes in status in progress."""

    if not log_ids:
        return True

    log_ids = [str(i) for i in log_ids]
    ids = ', '.join(log_ids)

    # Use SELECT FOR UPDATE to prevent concurrent modifications
    sql_update = f"""
    UPDATE custom_ddl_changes_log
    SET processing = True, updated_at = CURRENT_TIMESTAMP
    WHERE id IN (
        SELECT id FROM custom_ddl_changes_log
        WHERE id IN ({ids}) AND processing = False
        FOR UPDATE SKIP LOCKED
    );"""

    success = execute(sql_query=sql_update)

    return success


def delete_processed_ddl_changes(log_ids: list):
    """Delete processed DDL changes from the database."""

    if not log_ids:
        return True

    log_ids = [str(i) for i in log_ids]
    ids = ', '.join(log_ids)

    # Use SELECT FOR UPDATE to prevent concurrent modifications
    sql_delete = f"""
    DELETE FROM custom_ddl_changes_log
    WHERE id IN (
        SELECT id FROM custom_ddl_changes_log
        WHERE id IN ({ids}) AND processing = True
        FOR UPDATE SKIP LOCKED
    );"""

    success = execute(sql_query=sql_delete)

    return success


def get_new_tables_in_log() -> list:
    """Check if table exists in the database."""

    # sql_select = f"""SELECT DISTINCT table_name
    # FROM custom_ddl_changes_log
    # WHERE event_type IN ('CREATE TABLE', 'SELECT INTO', 'CREATE TABLE AS', 'ALTER TABLE')
    # AND processing = FALSE
    # AND (
    #     to_regclass(table_name) IS NOT NULL
    #     OR to_regclass('{geodatabase_schema}.' || table_name) IS NOT NULL
    # )
    # ORDER BY table_name;"""

    event_types_to_log = ', '.join(f"'{e}'" for e in EVENTS_TO_LOG)
    sql_select = f"""SELECT DISTINCT table_name
    FROM custom_ddl_changes_log
    WHERE event_type IN ({event_types_to_log})
    AND processing = FALSE
    AND to_regclass(table_name) IS NOT NULL
    ORDER BY table_name;"""
    results = select(sql_select)

    return results


def grant_table_permissions(table_name):
    """Grant SELECT permissions on a table to the geonode role."""

    geonode_role = geonode_user
    table_name = table_name.replace('"', '')

    if '.' in table_name:
        table_parts = table_name.split('.')
        if len(table_parts) > 1:
            table_name = table_parts[-1]

    sql_grant = f'GRANT SELECT ON TABLE {geodatabase_schema}."{table_name}" TO {geonode_role};'

    conn = get_connection()
    success = execute(sql_query=sql_grant, conn=conn)
    if not success:
        log_error(f'ERROR: {sql_grant}\n while granting permissions on table {table_name} to role {geonode_role}')

    conn.close()

    return success


def grant_table_owner(table_name):
    """Grant ownership of a table to the geonode role."""

    table_name = table_name.replace('"', '')

    if '.' in table_name:
        table_parts = table_name.split('.')
        if len(table_parts) > 1:
            table_name = table_parts[-1]

    sql_select = f"""SELECT pg_get_userbyid(c.relowner) AS owner
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE c.relkind = 'r' AND n.nspname || '.' || c.relname = '{geodatabase_schema}.{table_name}';"""

    conn = get_connection()
    result = select(sql_query=sql_select, conn=conn)
    owner = None
    if result and 'owner' in result[0]:
        owner = result[0]['owner']

    conn.close()

    return owner
