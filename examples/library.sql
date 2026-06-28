CREATE TABLE authors (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE
);

CREATE TABLE books (
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  author_id INTEGER NOT NULL,
  year INTEGER
);

INSERT INTO authors VALUES
  (1, 'Ursula K. Le Guin'),
  (2, 'Octavia E. Butler'),
  (3, 'N. K. Jemisin');

INSERT INTO books VALUES
  (1, 'A Wizard of Earthsea', 1, 1968),
  (2, 'Kindred', 2, 1979),
  (3, 'The Fifth Season', 3, 2015);

SELECT books.title, authors.name AS author, books.year
FROM books
JOIN authors ON books.author_id = authors.id
ORDER BY books.year;
