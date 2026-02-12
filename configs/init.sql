-- AI Stack Database Schema v5.5.0
-- This script is idempotent and can be run multiple times safely.

-- Create extensions if they don't exist
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- Create a table to track schema migrations
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Migration version 1: Initial Schema
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version = 1) THEN
        RAISE NOTICE 'Applying migration version 1: Initial Schema';

        -- System logs table
        CREATE TABLE IF NOT EXISTS system_logs (
            id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            service TEXT NOT NULL,
            level TEXT NOT NULL,
            message TEXT NOT NULL,
            metadata JSONB DEFAULT '{}'
        );
        CREATE INDEX IF NOT EXISTS idx_logs_timestamp ON system_logs(timestamp DESC);
        COMMENT ON TABLE system_logs IS 'For general system-level logging from various services.';

        -- Audit log for AI workflows
        CREATE TABLE IF NOT EXISTS audit_log (
            id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            flow_name TEXT,
            step TEXT,
            status TEXT,
            details JSONB,
            duration_ms INTEGER
        );
        CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(created_at DESC);
        COMMENT ON TABLE audit_log IS 'Tracks the execution and results of AI workflow steps.';

        -- Record that this migration has been applied
        INSERT INTO schema_migrations (version) VALUES (1);
        RAISE NOTICE 'Migration version 1 applied successfully.';
    ELSE
        RAISE NOTICE 'Migration version 1 already applied, skipping.';
    END IF;
END $$;

-- You can add future migrations here in a similar DO-END block, incrementing the version number.
-- For example:
--
-- DO $$
-- BEGIN
--     IF NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version = 2) THEN
--         RAISE NOTICE 'Applying migration version 2: Add new table';
--         CREATE TABLE new_feature_table (...);
--         INSERT INTO schema_migrations (version) VALUES (2);
--         RAISE NOTICE 'Migration version 2 applied successfully.';
--     ELSE
--         RAISE NOTICE 'Migration version 2 already applied, skipping.';
--     END IF;
-- END $$;
