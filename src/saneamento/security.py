import psycopg
from psycopg import sql

from saneamento.config import Settings


def provisionar_pbi_reader(settings: Settings) -> None:
    """Provisiona o usuário somente leitura de BI restrito aos schemas dw e quality."""
    role_name = settings.pbi_reader_user.strip()
    password = settings.pbi_reader_password.strip()
    if not role_name:
        raise ValueError("pbi_reader_user não pode ser vazio")
    if not password:
        raise ValueError("pbi_reader_password não pode ser vazio")
    if role_name == settings.postgres_user:
        raise ValueError("pbi_reader_user não pode ser igual a postgres_user")

    role_id = sql.Identifier(role_name)
    db_id = sql.Identifier(settings.postgres_db)
    pwd_lit = sql.Literal(password)

    with psycopg.connect(settings.dsn, autocommit=True) as conn:
        existe = conn.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = %s",
            (role_name,),
        ).fetchone()
        verbo = "ALTER ROLE" if existe is not None else "CREATE ROLE"
        conn.execute(
            sql.SQL(
                "{verbo} {role} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                "NOINHERIT NOREPLICATION PASSWORD {pwd}"
            ).format(
                verbo=sql.SQL(verbo),
                role=role_id,
                pwd=pwd_lit,
            )
        )

        # Restringe privilégios de banco (apenas CONNECT)
        conn.execute(
            sql.SQL("REVOKE CREATE, TEMPORARY ON DATABASE {db} FROM PUBLIC, {role}").format(
                db=db_id,
                role=role_id,
            )
        )
        conn.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {db} TO {role}").format(
                db=db_id,
                role=role_id,
            )
        )

        # Bloqueio total de staging e public (incluindo PUBLIC)
        conn.execute(
            sql.SQL("REVOKE ALL ON SCHEMA staging FROM PUBLIC, {role}").format(role=role_id)
        )
        conn.execute(
            sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA staging FROM PUBLIC, {role}").format(
                role=role_id
            )
        )
        conn.execute(
            sql.SQL("REVOKE ALL ON ALL SEQUENCES IN SCHEMA staging FROM PUBLIC, {role}").format(
                role=role_id
            )
        )
        conn.execute(
            sql.SQL("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA staging FROM PUBLIC, {role}").format(
                role=role_id
            )
        )
        conn.execute(
            sql.SQL(
                "ALTER DEFAULT PRIVILEGES IN SCHEMA staging "
                "REVOKE ALL ON TABLES FROM PUBLIC, {role}"
            ).format(role=role_id)
        )
        conn.execute(
            sql.SQL(
                "ALTER DEFAULT PRIVILEGES IN SCHEMA staging "
                "REVOKE ALL ON SEQUENCES FROM PUBLIC, {role}"
            ).format(role=role_id)
        )
        conn.execute(
            sql.SQL(
                "ALTER DEFAULT PRIVILEGES IN SCHEMA staging "
                "REVOKE ALL ON FUNCTIONS FROM PUBLIC, {role}"
            ).format(role=role_id)
        )
        conn.execute(
            sql.SQL("REVOKE ALL ON SCHEMA public FROM PUBLIC, {role}").format(role=role_id)
        )
        conn.execute(
            sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC, {role}").format(
                role=role_id
            )
        )

        # Somente leitura em dw e quality (tabelas e views atuais e futuras; sem EXECUTE em funções)
        conn.execute(sql.SQL("REVOKE ALL ON SCHEMA dw, quality FROM {role}").format(role=role_id))
        conn.execute(
            sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA dw, quality FROM {role}").format(
                role=role_id
            )
        )
        conn.execute(
            sql.SQL("REVOKE ALL ON ALL SEQUENCES IN SCHEMA dw, quality FROM {role}").format(
                role=role_id
            )
        )
        conn.execute(
            sql.SQL(
                "REVOKE ALL ON ALL FUNCTIONS IN SCHEMA dw, quality FROM PUBLIC, {role}"
            ).format(role=role_id)
        )
        conn.execute(
            sql.SQL(
                "ALTER DEFAULT PRIVILEGES IN SCHEMA dw REVOKE ALL ON FUNCTIONS FROM PUBLIC, {role}"
            ).format(role=role_id)
        )
        conn.execute(
            sql.SQL(
                "ALTER DEFAULT PRIVILEGES IN SCHEMA quality "
                "REVOKE ALL ON FUNCTIONS FROM PUBLIC, {role}"
            ).format(role=role_id)
        )
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA dw, quality TO {role}").format(role=role_id))
        conn.execute(
            sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA dw, quality TO {role}").format(
                role=role_id
            )
        )
        conn.execute(
            sql.SQL(
                "ALTER DEFAULT PRIVILEGES IN SCHEMA dw GRANT SELECT ON TABLES TO {role}"
            ).format(role=role_id)
        )
        conn.execute(
            sql.SQL(
                "ALTER DEFAULT PRIVILEGES IN SCHEMA quality GRANT SELECT ON TABLES TO {role}"
            ).format(role=role_id)
        )
