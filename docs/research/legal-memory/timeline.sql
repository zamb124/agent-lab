-- Запуск из корня репозитория: sqlite3 :memory: < docs/research/legal-memory/timeline.sql
-- Исследовательский макет. Только выбор фрагмента и источников, без расчёта выплат.
-- Даты релизов и покрытие вымышлены. Границы замен текста сверены по двум законам.
.bail on
.headers on
.mode column
PRAGMA foreign_keys = ON;
CREATE TEMP TABLE source (
    eo TEXT PRIMARY KEY, published TEXT NOT NULL, pages INTEGER NOT NULL
);
INSERT INTO source VALUES
 ('0001202404220041','2024-04-22',3),
 ('0001202605250023','2026-05-25',8);

CREATE TEMP TABLE snapshot (
    id TEXT PRIMARY KEY, known_at TEXT NOT NULL, through_day TEXT NOT NULL, revoked INTEGER NOT NULL
);
INSERT INTO snapshot VALUES
 ('S1','2025-01-02','2025-01-01',0),
 ('S2','2026-09-04','2026-09-03',0),
 ('bad','2026-09-05','2026-09-03',0),
 ('withdrawn','2026-09-06','2026-09-03',1);

CREATE TEMP TABLE version (
    id TEXT PRIMARY KEY, unit TEXT NOT NULL, valid_from TEXT NOT NULL, eo TEXT REFERENCES source
);
INSERT INTO version VALUES
 ('v91','TK.152.1','2024-09-01','0001202404220041'),
 ('v144','TK.152.1','2026-09-01','0001202605250023');

-- valid_until включается в конкретный снимок. Сведения 2026 года не меняют S1.
CREATE TEMP TABLE member (
    release TEXT REFERENCES snapshot, v TEXT REFERENCES version, valid_until TEXT,
    PRIMARY KEY(release,v)
);
INSERT INTO member VALUES
 ('S1','v91',NULL),
 ('S2','v91','2026-09-01'), ('S2','v144',NULL),
 ('bad','v91',NULL), ('bad','v144',NULL),
 ('withdrawn','v144',NULL);

CREATE TEMP TABLE edge (
    v TEXT REFERENCES version, role TEXT, locator TEXT, first_page INTEGER, last_page INTEGER,
    PRIMARY KEY(v,role,locator)
);
INSERT INTO edge VALUES
 ('v91','wording','ст. 1',1,2), ('v91','effective','ст. 3',3,3),
 ('v91','transition','ст. 2',2,2),
 ('v144','wording','ст. 1 п. 6',5,6), ('v144','effective','ст. 2',8,8);

-- Пустая дата означает вопрос об обстоятельствах, для которых дата существенна.
CREATE TEMP TABLE scenario (
    id TEXT PRIMARY KEY, release TEXT, unit TEXT, event_day TEXT, expected TEXT
);
INSERT INTO scenario VALUES
 ('01','S2','TK.152.1','2024-08-31','gap'),
 ('02','S2','TK.152.1','2024-09-01','v91'),
 ('03','S2','TK.152.1','2026-05-25','v91'),
 ('04','S2','TK.152.1','2026-08-31','v91'),
 ('05','S2','TK.152.1','2026-09-01','v144'),
 ('06','S2','TK.152.1','2026-09-04','stale'),
 ('07','S1','TK.152.1','2026-09-01','stale'),
 ('08','S1','TK.152.1','2024-12-01','v91'),
 ('09','S2','TK.152.1',NULL,'ask_date'),
 ('10','S2','TK.152.2','2026-09-01','gap'),
 ('11','bad','TK.152.1','2026-09-01','conflict'),
 ('12','withdrawn','TK.152.1','2026-09-01','unavailable'),
 ('13','other','TK.152.1','2026-09-01','unavailable');

CREATE TEMP VIEW candidate AS
 SELECT q.id, v.id AS v
 FROM scenario q JOIN snapshot s ON s.id=q.release
 JOIN member m ON m.release=s.id JOIN version v ON v.id=m.v AND v.unit=q.unit
 JOIN source a ON a.eo=v.eo
 WHERE s.revoked=0 AND a.published<=s.known_at AND q.event_day<=s.through_day
   AND v.valid_from<=q.event_day AND (m.valid_until IS NULL OR q.event_day<m.valid_until);
CREATE TEMP VIEW result AS
 SELECT q.id,q.release,q.event_day,q.expected,
   CASE WHEN s.id IS NULL OR s.revoked THEN 'unavailable'
        WHEN q.event_day IS NULL THEN 'ask_date'
        WHEN q.event_day>s.through_day THEN 'stale'
        WHEN count(c.v)=0 THEN 'gap'
        WHEN count(c.v)>1 THEN 'conflict'
        ELSE min(c.v) END AS actual
 FROM scenario q LEFT JOIN snapshot s ON s.id=q.release
 LEFT JOIN candidate c ON c.id=q.id GROUP BY q.id;
SELECT * FROM result ORDER BY id;
SELECT DISTINCT r.actual, v.eo, e.role,e.locator,e.first_page,e.last_page
 FROM result r JOIN version v ON v.id=r.actual JOIN edge e ON e.v=v.id
 ORDER BY v.eo,e.first_page;
CREATE TEMP TABLE assertions (ok INTEGER NOT NULL CHECK(ok=1));
INSERT INTO assertions SELECT count(*)=13 AND min(expected=actual)=1 FROM result;
INSERT INTO assertions SELECT count(*)=0 FROM edge e JOIN version v ON v.id=e.v
 JOIN source a ON a.eo=v.eo WHERE first_page<1 OR first_page>last_page OR last_page>a.pages;
INSERT INTO assertions SELECT count(*)=0 FROM version v WHERE
 (SELECT count(DISTINCT role) FROM edge WHERE edge.v=v.id AND role IN ('wording','effective'))<>2;
INSERT INTO assertions SELECT count(*)=1 FROM edge WHERE v='v91' AND role='transition' AND first_page=2;
SELECT 'OK' AS checks, count(*) AS scenarios FROM result;
