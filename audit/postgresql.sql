CREATE OR REPLACE FUNCTION up4pay_preserve_events() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'append only';
END;
$$;
CREATE OR REPLACE TRIGGER up4pay_history_guard BEFORE UPDATE OR DELETE OR TRUNCATE
ON up4pay_events FOR EACH STATEMENT EXECUTE FUNCTION up4pay_preserve_events();
