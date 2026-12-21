CREATE TRIGGER IF NOT EXISTS up4pay_history_update BEFORE UPDATE ON up4pay_events
BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER IF NOT EXISTS up4pay_history_delete BEFORE DELETE ON up4pay_events
BEGIN SELECT RAISE(ABORT, 'append only'); END;
