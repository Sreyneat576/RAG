"""Adds the document title to passages that were saved without it, and makes their vectors again.

Needed once after database/07_document_title.sql, or after an older backup was put back. Safe to run again.
    docker compose exec ingest python add_titles.py
"""

from save import ADDING_FILES_LOCK, connect, create_vectors, document_title, free_memory, text_for_search


def main() -> None:
    with connect() as connection:
        connection.execute("SELECT pg_advisory_lock(%s)", [ADDING_FILES_LOCK])  # questions wait meanwhile
        rows = connection.execute(
            """SELECT p.id, d.file_name, p.heading, p.content FROM passages p JOIN documents d ON d.id = p.document_id
               WHERE p.title = '' ORDER BY p.id"""
        ).fetchall()
        if not rows:
            print("All passages already have a title.")
            return
        free_memory()
        titles = [document_title(name) for _, name, _, _ in rows]
        vectors = create_vectors([text_for_search(t, heading, content) for t, (_, _, heading, content) in zip(titles, rows)])
        with connection.transaction(), connection.cursor() as cursor:  # all passages or none
            cursor.executemany(
                "UPDATE passages SET title = %s, embedding = %s WHERE id = %s",
                [[t, v, row[0]] for t, v, row in zip(titles, vectors, rows, strict=True)],
            )
        print(f"{len(rows)} passages have a title now.")


if __name__ == "__main__":
    main()
