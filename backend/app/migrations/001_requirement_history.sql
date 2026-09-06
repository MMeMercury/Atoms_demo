-- Existing projects/users remain the owning entities.
CREATE TABLE conversations (
 id TEXT PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(id,project_id)
);
CREATE TABLE utterances (
 id TEXT PRIMARY KEY, project_id INTEGER NOT NULL, conversation_id TEXT NOT NULL,
 request_key TEXT NOT NULL, payload_hash TEXT NOT NULL, source_text TEXT NOT NULL CHECK(length(trim(source_text))>0),
 dialogue_acts TEXT NOT NULL CHECK(json_valid(dialogue_acts)),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 UNIQUE(project_id,request_key), UNIQUE(id,project_id),
 FOREIGN KEY(conversation_id,project_id) REFERENCES conversations(id,project_id)
);
CREATE TABLE semantic_units (
 id TEXT PRIMARY KEY, project_id INTEGER NOT NULL, utterance_id TEXT NOT NULL, ordinal INTEGER NOT NULL CHECK(ordinal>=0),
 unit_json TEXT NOT NULL CHECK(json_valid(unit_json)),
 UNIQUE(id,utterance_id,project_id), UNIQUE(utterance_id,ordinal),
 FOREIGN KEY(utterance_id,project_id) REFERENCES utterances(id,project_id)
);
CREATE TABLE requirement_mappings (
 id TEXT PRIMARY KEY, project_id INTEGER NOT NULL, utterance_id TEXT NOT NULL, semantic_unit_id TEXT NOT NULL,
 field_key TEXT NOT NULL, normalized_value TEXT NOT NULL CHECK(length(trim(normalized_value))>0),
 confidence REAL NOT NULL CHECK(confidence BETWEEN 0 AND 1),
 ontology_version TEXT NOT NULL,
 UNIQUE(id,utterance_id,project_id),
 FOREIGN KEY(semantic_unit_id,utterance_id,project_id) REFERENCES semantic_units(id,utterance_id,project_id)
);
CREATE TABLE requirement_facts (
 id TEXT PRIMARY KEY, project_id INTEGER NOT NULL, utterance_id TEXT NOT NULL, mapping_id TEXT NOT NULL,
 supersedes_id TEXT, disposition TEXT NOT NULL CHECK(disposition IN ('ACTIVE','REMOVED','REJECTED')),
 scope TEXT NOT NULL CHECK(scope IN ('V0','FUTURE','CURRENT','UNSPECIFIED')),
 explicitness TEXT NOT NULL CHECK(explicitness IN ('EXPLICIT','TENTATIVE','INFERRED')),
 priority TEXT NOT NULL CHECK(priority IN ('P0','P1','P2','P3','UNSPECIFIED')),
 polarity TEXT NOT NULL CHECK(polarity IN ('POSITIVE','NEGATIVE','UNSPECIFIED')),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 UNIQUE(id,project_id), UNIQUE(id,utterance_id,project_id), UNIQUE(supersedes_id),
 FOREIGN KEY(mapping_id,utterance_id,project_id) REFERENCES requirement_mappings(id,utterance_id,project_id),
 FOREIGN KEY(supersedes_id,project_id) REFERENCES requirement_facts(id,project_id),
 CHECK(supersedes_id IS NULL OR supersedes_id != id)
);
CREATE TABLE requirement_patches (
 id TEXT PRIMARY KEY, project_id INTEGER NOT NULL, utterance_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
 act TEXT NOT NULL CHECK(act IN ('ADD','MODIFY','REMOVE','CONFIRM','REJECT','PRIORITIZE','DEFER')),
 before_fact_id TEXT, after_fact_id TEXT NOT NULL,
 UNIQUE(utterance_id,ordinal),
 FOREIGN KEY(before_fact_id,project_id) REFERENCES requirement_facts(id,project_id),
 FOREIGN KEY(after_fact_id,utterance_id,project_id) REFERENCES requirement_facts(id,utterance_id,project_id)
);
CREATE TABLE requirement_snapshots (
 id TEXT PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id), utterance_id TEXT NOT NULL,
 revision INTEGER NOT NULL CHECK(revision>0), state_json TEXT NOT NULL CHECK(json_valid(state_json)),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 UNIQUE(project_id,revision), UNIQUE(utterance_id),
 FOREIGN KEY(utterance_id,project_id) REFERENCES utterances(id,project_id)
);
CREATE INDEX idx_conversations_project ON conversations(project_id);
CREATE INDEX idx_utterances_conversation ON utterances(conversation_id,created_at,id);
CREATE INDEX idx_units_utterance ON semantic_units(utterance_id,project_id);
CREATE INDEX idx_mappings_unit ON requirement_mappings(semantic_unit_id);
CREATE INDEX idx_facts_project ON requirement_facts(project_id,disposition,scope);
CREATE INDEX idx_facts_utterance ON requirement_facts(utterance_id);
CREATE INDEX idx_facts_mapping ON requirement_facts(mapping_id);
CREATE INDEX idx_patches_project_turn ON requirement_patches(project_id,utterance_id,ordinal);
CREATE VIEW current_requirement_facts AS
 SELECT f.*,m.field_key,m.normalized_value FROM requirement_facts f
 JOIN requirement_mappings m ON m.id=f.mapping_id
 WHERE f.disposition='ACTIVE' AND f.explicitness='EXPLICIT'
 AND NOT EXISTS(SELECT 1 FROM requirement_facts newer WHERE newer.supersedes_id=f.id);
CREATE VIEW superseded_requirement_facts AS
 SELECT f.*,newer.id AS superseded_by FROM requirement_facts f
 JOIN requirement_facts newer ON newer.supersedes_id=f.id;
CREATE TRIGGER utterances_no_update BEFORE UPDATE ON utterances BEGIN SELECT RAISE(ABORT,'requirement history is append-only'); END;
CREATE TRIGGER utterances_no_delete BEFORE DELETE ON utterances BEGIN SELECT RAISE(ABORT,'requirement history is append-only'); END;
CREATE TRIGGER semantic_units_no_update BEFORE UPDATE ON semantic_units BEGIN SELECT RAISE(ABORT,'requirement history is append-only'); END;
CREATE TRIGGER semantic_units_no_delete BEFORE DELETE ON semantic_units BEGIN SELECT RAISE(ABORT,'requirement history is append-only'); END;
CREATE TRIGGER requirement_mappings_no_update BEFORE UPDATE ON requirement_mappings BEGIN SELECT RAISE(ABORT,'requirement history is append-only'); END;
CREATE TRIGGER requirement_mappings_no_delete BEFORE DELETE ON requirement_mappings BEGIN SELECT RAISE(ABORT,'requirement history is append-only'); END;
CREATE TRIGGER requirement_facts_no_update BEFORE UPDATE ON requirement_facts BEGIN SELECT RAISE(ABORT,'requirement history is append-only'); END;
CREATE TRIGGER requirement_facts_no_delete BEFORE DELETE ON requirement_facts BEGIN SELECT RAISE(ABORT,'requirement history is append-only'); END;
CREATE TRIGGER requirement_patches_no_update BEFORE UPDATE ON requirement_patches BEGIN SELECT RAISE(ABORT,'requirement history is append-only'); END;
CREATE TRIGGER requirement_patches_no_delete BEFORE DELETE ON requirement_patches BEGIN SELECT RAISE(ABORT,'requirement history is append-only'); END;
CREATE TRIGGER requirement_snapshots_no_update BEFORE UPDATE ON requirement_snapshots BEGIN SELECT RAISE(ABORT,'requirement history is append-only'); END;
CREATE TRIGGER requirement_snapshots_no_delete BEFORE DELETE ON requirement_snapshots BEGIN SELECT RAISE(ABORT,'requirement history is append-only'); END;
