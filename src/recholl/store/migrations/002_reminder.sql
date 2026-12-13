-- When the day's reminder was sent (ISO 8601 UTC): no second send after a restart, and the
-- send log M9 reads.
ALTER TABLE daily_session ADD COLUMN sent_at TEXT;
