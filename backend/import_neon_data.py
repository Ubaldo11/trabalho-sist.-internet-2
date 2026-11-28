import argparse
import csv
import datetime
import os
import pathlib
import sys
from collections import Counter
from decimal import Decimal, InvalidOperation

import psycopg2
from dotenv import load_dotenv
from psycopg2.extras import execute_values

BASE_DIR = pathlib.Path(__file__).resolve().parent.parent
load_dotenv(dotenv_path=BASE_DIR / ".env")

BATCH_SIZE = 2000
RETIRED_MALFORMED_RECORD = 335_069
VALID_UFS = {
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA",
    "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN",
    "RS", "RO", "RR", "SC", "SP", "SE", "TO",
}

ACTIVE_INSERT = """
INSERT INTO servidores (
    nome, cpf, codigo_da_carreira, descricao_do_cargo_emprego,
    uf_da_upag_de_vinculacao, denominacao_do_orgao_de_atuacao,
    mes_de_referencia, valor_da_remuneracao
) VALUES %s
"""

RETIRED_INSERT = """
INSERT INTO servidores_aposentados (
    nome, cpf, matricula_do_servidor, nome_do_orgao, sigla_do_orgao,
    codigo_do_orgao_superior, cargo, classe, padrao, referencia, nivel,
    tipo_de_aposentadoria, fundamentacao_da_inatividade, nome_diploma_legal,
    data_publicacao_do_diploma_legal, ocorrencia_de_ingresso_no_servico_publico,
    data_de_ocorrencia_de_ingresso_no_servico_publico,
    valor_do_rendimento_liquido, uf
) VALUES %s
"""

RETIRED_TEXT_LIMITS = {
    0: 255,
    1: 20,
    2: 50,
    3: 255,
    4: 50,
    5: 50,
    6: 255,
    7: 10,
    8: 10,
    9: 10,
    10: 10,
    11: 255,
    12: 255,
    13: 255,
    15: 255,
}


def parse_amount(value):
    value = value.strip()
    if not value:
        return None, False

    normalized = value.replace(".", "").replace(",", ".") if "," in value else value
    try:
        amount = Decimal(normalized).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None, True

    if not amount.is_finite() or abs(amount) > Decimal("99999999999999.99"):
        return None, True
    return amount, False


def parse_date(value):
    value = value.strip()
    if not value:
        return None, False

    value = value.removesuffix(".0")
    try:
        parsed = datetime.datetime.strptime(value.zfill(8), "%d%m%Y")
    except ValueError:
        return None, True
    return parsed.date(), False


def new_stats():
    return Counter()


def iter_active_rows(path, stats):
    csv.field_size_limit(100_000_000)
    with path.open(encoding="iso-8859-1", newline="") as source:
        reader = csv.reader(source, delimiter=";", strict=False)
        for record_number, row in enumerate(reader, start=1):
            stats["source_records"] += 1
            if record_number == 1:
                if len(row) != 1:
                    raise ValueError("Unexpected first record in active data file.")
                continue
            if len(row) != 9 or row[8].strip():
                raise ValueError(
                    f"Unexpected field layout in active data record {record_number}."
                )

            uf = row[4].strip().upper()
            if uf not in VALID_UFS:
                stats["skipped_invalid_uf"] += 1
                continue

            name = row[0].strip()
            if not name:
                stats["skipped_blank_name"] += 1
                continue

            amount, invalid_amount = parse_amount(row[7])
            stats["invalid_amount"] += invalid_amount
            stats["accepted"] += 1
            yield (
                name,
                row[1].strip() or None,
                row[2].strip() or None,
                row[3].strip() or None,
                uf,
                row[5].strip() or None,
                row[6].strip() or None,
                amount,
            )


def iter_retired_rows(path, stats):
    csv.field_size_limit(100_000_000)
    with path.open(encoding="iso-8859-1", newline="") as source:
        reader = csv.reader(source, delimiter=";", strict=False)
        for record_number, row in enumerate(reader, start=1):
            stats["source_records"] += 1
            if record_number == RETIRED_MALFORMED_RECORD:
                if len(row) != 18:
                    raise ValueError(
                        "Reviewed malformed-quote record no longer matches its expected width."
                    )
                stats["skipped_malformed_quote"] += 1
                continue
            if len(row) != 18:
                stats["skipped_irregular_width"] += 1
                continue
            if any(
                len(row[position].strip()) > limit
                for position, limit in RETIRED_TEXT_LIMITS.items()
            ):
                stats["skipped_overlength"] += 1
                continue

            name = row[0].strip()
            if not name:
                raise ValueError(
                    f"Retired data record {record_number} has no required name."
                )

            publication_date, invalid_publication_date = parse_date(row[14])
            service_entry_date, invalid_service_entry_date = parse_date(row[16])
            amount, invalid_amount = parse_amount(row[17])
            stats["invalid_date"] += (
                invalid_publication_date + invalid_service_entry_date
            )
            stats["invalid_amount"] += invalid_amount
            stats["accepted"] += 1
            yield (
                name,
                row[1].strip() or None,
                row[2].strip() or None,
                row[3].strip() or None,
                row[4].strip() or None,
                row[5].strip() or None,
                row[6].strip() or None,
                row[7].strip() or None,
                row[8].strip() or None,
                row[9].strip() or None,
                row[10].strip() or None,
                row[11].strip() or None,
                row[12].strip() or None,
                row[13].strip() or None,
                publication_date,
                row[15].strip() or None,
                service_entry_date,
                amount,
                None,
            )


def scan_file(path, row_iterator):
    stats = new_stats()
    for _ in row_iterator(path, stats):
        pass
    return stats


def print_stats(label, stats):
    skipped = (
        stats["skipped_invalid_uf"]
        + stats["skipped_irregular_width"]
        + stats["skipped_blank_name"]
        + stats["skipped_malformed_quote"]
        + stats["skipped_overlength"]
    )
    print(
        f"{label}: source_records={stats['source_records']}, "
        f"accepted={stats['accepted']}, skipped={skipped}, "
        f"invalid_amounts_set_null={stats['invalid_amount']}, "
        f"invalid_dates_set_null={stats['invalid_date']}"
    )


def connect_to_database():
    required = ("DB_HOST", "DB_NAME", "DB_USER", "DB_PASS", "DB_PORT")
    missing = [key for key in required if not os.getenv(key)]
    if missing:
        raise ValueError("Missing required database settings in the local environment.")
    if os.getenv("DB_SSLMODE") != "require":
        raise ValueError("DB_SSLMODE must be set to require for this import.")

    return psycopg2.connect(
        host=os.environ["DB_HOST"],
        dbname=os.environ["DB_NAME"],
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASS"],
        port=os.environ["DB_PORT"],
        sslmode="require",
        connect_timeout=10,
    )


def insert_rows(cursor, path, row_iterator, stats, statement, label):
    batch = []
    imported = 0
    last_reported = 0
    for row in row_iterator(path, stats):
        batch.append(row)
        if len(batch) == BATCH_SIZE:
            execute_values(cursor, statement, batch, page_size=BATCH_SIZE)
            imported += len(batch)
            batch.clear()
            if imported - last_reported >= 100_000:
                print(f"{label}: inserted={imported}")
                last_reported = imported
    if batch:
        execute_values(cursor, statement, batch, page_size=BATCH_SIZE)
        imported += len(batch)
    return imported


def main():
    parser = argparse.ArgumentParser(
        description="Validate or import the reviewed local data files into Neon."
    )
    parser.add_argument("--active-file", required=True, type=pathlib.Path)
    parser.add_argument("--retired-file", required=True, type=pathlib.Path)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Insert the reviewed records. Without this flag, only validate files.",
    )
    args = parser.parse_args()

    active_path = args.active_file.resolve(strict=True)
    retired_path = args.retired_file.resolve(strict=True)
    if active_path.name != "CARREIRA_082026.txt":
        raise ValueError("Unexpected active data filename.")
    if retired_path.name != "APOSENTADOS_052026_FULL.csv":
        raise ValueError("Unexpected retired data filename.")

    active_stats = scan_file(active_path, iter_active_rows)
    retired_stats = scan_file(retired_path, iter_retired_rows)

    if active_stats["accepted"] != 1_092_160:
        raise ValueError("Active-file validation count differs from the reviewed file.")
    if active_stats["skipped_invalid_uf"] != 134:
        raise ValueError("Active-file invalid-UF count differs from the reviewed file.")
    if active_stats["skipped_blank_name"] != 2:
        raise ValueError("Active-file blank-name count differs from the reviewed file.")
    if retired_stats["accepted"] != 398_926:
        raise ValueError("Retired-file validation count differs from the reviewed file.")
    if retired_stats["skipped_irregular_width"] != 121:
        raise ValueError("Retired-file irregular-row count differs from the reviewed file.")
    if retired_stats["skipped_malformed_quote"] != 1:
        raise ValueError("Retired-file malformed-quote count differs from the reviewed file.")
    if retired_stats["skipped_overlength"] != 4:
        raise ValueError("Retired-file overlength count differs from the reviewed file.")

    print_stats("active", active_stats)
    print_stats("retired", retired_stats)
    print("retired_uf=not present in reviewed regular rows; stored as NULL")

    if not args.apply:
        print("mode=validation_only; no database changes made")
        return

    conn = connect_to_database()
    try:
        with conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT COUNT(*) FROM servidores")
                active_existing = cursor.fetchone()[0]
                cursor.execute("SELECT COUNT(*) FROM servidores_aposentados")
                retired_existing = cursor.fetchone()[0]
                if active_existing or retired_existing:
                    raise ValueError(
                        "Import requires both destination tables to be empty."
                    )

                active_imported = insert_rows(
                    cursor,
                    active_path,
                    iter_active_rows,
                    new_stats(),
                    ACTIVE_INSERT,
                    "active",
                )
                retired_imported = insert_rows(
                    cursor,
                    retired_path,
                    iter_retired_rows,
                    new_stats(),
                    RETIRED_INSERT,
                    "retired",
                )
                if (
                    active_imported != active_stats["accepted"]
                    or retired_imported != retired_stats["accepted"]
                ):
                    raise ValueError("Inserted row counts differ from preflight.")

                cursor.execute("SELECT COUNT(*) FROM servidores")
                active_total = cursor.fetchone()[0]
                cursor.execute("SELECT COUNT(*) FROM servidores_aposentados")
                retired_total = cursor.fetchone()[0]
                if (
                    active_total != active_imported
                    or retired_total != retired_imported
                ):
                    raise ValueError("Database row counts differ from inserted counts.")

        with conn.cursor() as cursor:
            cursor.execute("SELECT pg_size_pretty(pg_database_size(current_database()))")
            database_size = cursor.fetchone()[0]
        print(
            f"import=committed; active={active_imported}; "
            f"retired={retired_imported}; database_size={database_size}"
        )
    except psycopg2.Error as exc:
        conn.rollback()
        print(f"database_import=failed; error_type={type(exc).__name__}", file=sys.stderr)
        raise SystemExit(1) from None
    finally:
        conn.close()


if __name__ == "__main__":
    main()
