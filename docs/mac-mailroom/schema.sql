CREATE TABLE contacts (
  id TEXT PRIMARY KEY,
  display_name TEXT, email TEXT, company TEXT, discipline TEXT, kind TEXT, stage TEXT, notes TEXT, match_confidence TEXT, confirmed INTEGER, confirmed_at TEXT, message_count INTEGER, first_seen_iso TEXT, last_seen_iso TEXT, profile TEXT, follow_up TEXT,
  alternate_emails TEXT, phone TEXT, links TEXT, match_evidence TEXT, same_company_others TEXT, unconfirmed_candidates TEXT, source TEXT, meetings TEXT, whatsapp TEXT, merged_from TEXT,
  -- Fields no version of this schema knew about, kept verbatim so an
  -- export is never lossy. One contact in the current store carries
  -- `candidates` and `source_rows` from an older import.
  extra_json TEXT,
  -- Exactly which keys the record had, in order. Absence is meaningful:
  -- `meetings` is on 94 of 251 contacts and merge_meetings.py is what
  -- puts it there. Emitting it as null everywhere would quietly change
  -- a file the rest of the pipeline reads.
  present_json TEXT,
  updated_at TEXT NOT NULL
, job_title TEXT, email_tags TEXT, location TEXT);
CREATE INDEX contacts_email ON contacts(email);
CREATE INDEX contacts_company ON contacts(company);
CREATE TABLE contact_cards (
  contact_id TEXT PRIMARY KEY,
  card_id TEXT,                -- Contacts.app's id, when linked
  status TEXT NOT NULL,        -- linked | review | create | removed | gone
  base TEXT,                   -- JSON, the agreed fields; null before a link
  candidates TEXT,             -- JSON, the cards it might be, for review
  note TEXT,                   -- why it is in review, or what went wrong
  at TEXT NOT NULL
);
CREATE TABLE opportunities (
  id TEXT PRIMARY KEY,
  contact_id TEXT NOT NULL,    -- the person or organisation it is with
  title TEXT NOT NULL,         -- what it is, one line
  notes TEXT,                  -- the longer context
  next_step TEXT,              -- the one thing to do next
  due TEXT,                    -- YYYY-MM-DD, when the next step is due
  stage TEXT NOT NULL,         -- one of PIPELINE_STAGES
  outcome TEXT,                -- won | lost | not_now, only when closed
  message_id TEXT,             -- the mail it came from, if any (raw id)
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  closed_at TEXT
, organisation TEXT, rank REAL, discipline TEXT, archived_at TEXT);

-- Pipeline stages in the Mac app (build_app.py PIPELINE_STAGES):
--   open = Open, talking = Talking, waiting = Waiting on them, active = Active, closed = Closed
-- Outcomes (only when closed): won = Won, lost = Lost, not_now = Not now
-- contacts.kind: person | organisation | unknown
-- JSON-in-TEXT columns: alternate_emails, links, meetings, merged_from, email_tags (lists); extra_json, present_json (objects)
-- Table layouts only. No rows from the owner database are in this repo, ever.
