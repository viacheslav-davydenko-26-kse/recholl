-- M8a: who owns a question. `repo`: imported from .recholl/questions/, retired when it leaves its
-- file. `server`: written by the server (GENERATION_MODE=server_api), in no file.
ALTER TABLE question ADD COLUMN origin TEXT NOT NULL DEFAULT 'repo'
    CHECK (origin IN ('repo', 'server'));
