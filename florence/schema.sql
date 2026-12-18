-- Florence record. 8 tables. Every fact is an entry with append-only revisions.

CREATE TABLE IF NOT EXISTS families (
  id               INTEGER PRIMARY KEY,
  token            TEXT NOT NULL UNIQUE,          -- the parent's link: a credential
  share_token      TEXT NOT NULL UNIQUE,          -- read-only link to the visit page
  tz               TEXT NOT NULL,                 -- IANA zone, from the phone at /start
  day_boundary     INTEGER NOT NULL DEFAULT 4,    -- "today" turns over at 04:00
  parent_name      TEXT NOT NULL DEFAULT 'Dana',
  child_name       TEXT NOT NULL DEFAULT 'Sam',
  child_age        INTEGER,
  diagnoses        TEXT,                          -- as the parent stated them
  profile_source   TEXT,                          -- json: where each profile fact came from
  visit_date       TEXT,                          -- next neurology visit, local date
  visit_text       TEXT,
  household        TEXT,                          -- other children's names, comma-separated: never the child logged
  created_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
  id           INTEGER PRIMARY KEY AUTOINCREMENT, -- thread cursor and processing order
  family_id    INTEGER NOT NULL REFERENCES families(id),
  direction    TEXT NOT NULL CHECK (direction IN ('in','out')),
  client_id    TEXT NOT NULL,
  payload_hash TEXT,                              -- same id with a different body is refused
  body_raw     TEXT NOT NULL,
  body         TEXT NOT NULL CHECK (length(body) BETWEEN 1 AND 4000),
  composed_at  TEXT,                              -- phone clock, evidence only
  received_at  TEXT NOT NULL,                     -- server clock
  anchor_at    TEXT NOT NULL,                     -- the "now" used to read "today"
  time_source  TEXT NOT NULL CHECK (time_source IN ('phone','server','untrusted')),
  turn_id      INTEGER REFERENCES turns(id),
  answer_to    INTEGER,                           -- question id, when sent from a button
  option_id    TEXT,
  meta         TEXT,                              -- json: options, cards, gate, status
  UNIQUE (family_id, direction, client_id)
);
CREATE INDEX IF NOT EXISTS messages_ungathered ON messages(family_id, id) WHERE direction = 'in' AND turn_id IS NULL;

CREATE TABLE IF NOT EXISTS turns (
  id              INTEGER PRIMARY KEY,
  family_id       INTEGER NOT NULL REFERENCES families(id),
  state           TEXT NOT NULL CHECK (state IN ('ready','processing','retry','done','failed')),
  attempts        INTEGER NOT NULL DEFAULT 0,
  next_attempt_at TEXT,
  anchor_at       TEXT NOT NULL,
  reader_json     TEXT,                           -- the stored reading, replayed after a crash
  reader_version  TEXT,
  error           TEXT,
  created_at      TEXT NOT NULL,
  done_at         TEXT
);
CREATE INDEX IF NOT EXISTS turns_pending ON turns(family_id, id) WHERE state IN ('ready','processing','retry');

CREATE TABLE IF NOT EXISTS entries (
  id         INTEGER PRIMARY KEY,
  family_id  INTEGER NOT NULL REFERENCES families(id),
  head_rev   INTEGER NOT NULL,                    -- moves only if it still points where the writer expected
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS entry_revisions (
  entry_id       INTEGER NOT NULL REFERENCES entries(id),
  rev            INTEGER NOT NULL,
  changeset_id   INTEGER NOT NULL REFERENCES changesets(id),
  status         TEXT NOT NULL CHECK (status IN ('active','retracted')),
  certainty      TEXT NOT NULL DEFAULT 'sure' CHECK (certainty IN ('sure','unsure','unresolved')),
  kind           TEXT NOT NULL CHECK (kind IN ('seizure','fall','sleep','food','mood_behavior','illness',
                   'dose_event','med','doctor_question','note')),
  count_min      INTEGER CHECK (count_min >= 0),  -- 0 is an explicit "none"; NULL is no number given
  count_max      INTEGER,
  count_text     TEXT,
  duration_s     INTEGER,
  duration_max_s INTEGER,
  duration_bound TEXT,
  duration_approx INTEGER NOT NULL DEFAULT 0,
  duration_text  TEXT,
  date_start     TEXT,                            -- local calendar date; NULL is undated
  date_end       TEXT,
  part           TEXT,
  time_local     TEXT,
  precision      TEXT NOT NULL,
  time_text      TEXT,
  time_flags     TEXT,
  scope          TEXT NOT NULL DEFAULT 'event' CHECK (scope IN ('event','day','part')),
  drug_key       TEXT,
  drug_text      TEXT,
  dose_json      TEXT,
  med_change     TEXT,                            -- start, change, stop, restate
  confirmed      INTEGER NOT NULL DEFAULT 1,      -- 0: a medicine change waiting on its date or meaning
  dose_event     TEXT,                            -- given, missed, late, extra, refused, rescue
  reporter       TEXT,
  tags           TEXT,                            -- json: injury, er, rescue, asleep
  words          TEXT NOT NULL,                   -- her words for this entry
  sources        TEXT NOT NULL,                   -- json: [{m, s, e, text}] clause excerpts
  note_reason    TEXT,
  created_at     TEXT NOT NULL,
  PRIMARY KEY (entry_id, rev),
  CHECK ((date_start IS NULL) = (precision = 'undated'))
);

CREATE TABLE IF NOT EXISTS changesets (
  id          INTEGER PRIMARY KEY,
  family_id   INTEGER NOT NULL REFERENCES families(id),
  turn_id     INTEGER REFERENCES turns(id),
  kind        TEXT NOT NULL CHECK (kind IN ('turn','answer','edit','undo','seed')),
  reverts_id  INTEGER REFERENCES changesets(id),
  reverted_by INTEGER REFERENCES changesets(id),
  summary     TEXT NOT NULL,
  items       TEXT NOT NULL,                      -- json: [{entry, before, after}]
  created_at  TEXT NOT NULL
);
DROP INDEX IF EXISTS changeset_once_per_turn;  -- a burst with an undo in it writes two changesets
CREATE INDEX IF NOT EXISTS changesets_family ON changesets(family_id, id);

CREATE TABLE IF NOT EXISTS pending_questions (
  id               INTEGER PRIMARY KEY,
  family_id        INTEGER NOT NULL REFERENCES families(id),
  kind             TEXT NOT NULL,                 -- day, kind, target, med_meaning, add_question, zero_conflict, digit
  status           TEXT NOT NULL CHECK (status IN ('queued','open','answered','expired','superseded')),
  prompt           TEXT NOT NULL,
  options          TEXT NOT NULL,                 -- json: [{id, n, label}]
  payload          TEXT NOT NULL,                 -- json: what each option does
  entry_id         INTEGER REFERENCES entries(id),
  entry_rev        INTEGER,                       -- the revision the question was about
  asked_message_id INTEGER REFERENCES messages(id),
  created_at       TEXT NOT NULL,
  opened_at        TEXT,
  expires_at       TEXT,
  answered_at      TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_question ON pending_questions(family_id) WHERE status = 'open';

CREATE TABLE IF NOT EXISTS onepagers (
  token             TEXT PRIMARY KEY,
  family_id         INTEGER NOT NULL REFERENCES families(id),
  visit_date        TEXT,
  visit_text        TEXT,
  window_days       INTEGER NOT NULL DEFAULT 28,
  source_message_id INTEGER REFERENCES messages(id),
  created_at        TEXT NOT NULL
);

CREATE VIEW IF NOT EXISTS current_entries AS
  SELECT e.family_id, r.* FROM entries e
  JOIN entry_revisions r ON r.entry_id = e.id AND r.rev = e.head_rev;
