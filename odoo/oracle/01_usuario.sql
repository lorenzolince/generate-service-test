-- =====================================================================
-- Demo Odoo → Generate Service → Oracle
-- 01: esquema propio de la demo (ejecutar como SYSTEM)
--
-- En Oracle XE 11g no hay bases "enchufables" (PDB): cada aplicación usa
-- su propio usuario/esquema. Este queda separado de las pruebas del kit (TEST).
-- =====================================================================

DECLARE
    v_existe NUMBER;
BEGIN
    SELECT COUNT(*) INTO v_existe FROM dba_users WHERE username = 'ODOO_DEMO';
    IF v_existe = 0 THEN
        EXECUTE IMMEDIATE 'CREATE USER ODOO_DEMO IDENTIFIED BY OdooDemo2026 DEFAULT TABLESPACE USERS QUOTA UNLIMITED ON USERS';
    END IF;
END;
/

GRANT CREATE SESSION, CREATE TABLE, CREATE SEQUENCE, CREATE PROCEDURE, CREATE VIEW, CREATE TYPE TO ODOO_DEMO
/
