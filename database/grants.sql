-- Run once in pgAdmin's Query Tool, connected to workshop_simulation as the postgres administrator.
-- Lets the application login (workshop_user) read and change data, but not alter the structure.

GRANT USAGE ON SCHEMA public TO workshop_user;

-- tables and sequences created from now on by postgres (i.e. by the Alembic migration)
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO workshop_user;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO workshop_user;

-- tables that already exist (harmless if there are none yet)
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO workshop_user;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO workshop_user;
