"""Transactional history repository; callers supply validated semantic decisions.

This stores an entire turn atomically; it does not infer patches from raw text.
Ownership is mandatory for every operation. Expected revision prevents stale
writes; request keys make identical retries idempotent. Use with database().
"""
import hashlib
import json
from typing import Literal
from uuid import uuid4
from pydantic import BaseModel, ConfigDict, Field
from .semantic_unit_schema import SemanticUnitBatch
from .dialogue_act_schema import DialogueActBatch
from .ontology import FIELDS, ONTOLOGY


def _json(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",", ":"))


def _id():
    return str(uuid4())


class MappingInput(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    unit_index: int = Field(ge=0)
    field_key: str
    normalized_value: str = Field(min_length=1,pattern=r"\S")
    confidence: float = Field(ge=0,le=1)


class PatchInput(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    act: Literal["ADD","MODIFY","REMOVE","CONFIRM","REJECT","PRIORITIZE","DEFER"]
    mapping_index: int = Field(ge=0)
    before_fact_id: str | None = None


class HistoryStore:
    def __init__(self, connection, user_id):
        self.db=connection
        self.user_id=user_id

    def _owner(self,project_id):
        if not self.db.execute("SELECT 1 FROM projects WHERE id=? AND user_id=?",(project_id,self.user_id)).fetchone():
            raise PermissionError("Project not found or inaccessible")

    def create_conversation(self,project_id):
        self._owner(project_id)
        identifier=_id()
        self.db.execute("INSERT INTO conversations(id,project_id) VALUES (?,?)",(identifier,project_id))
        return identifier

    def current(self,project_id):
        self._owner(project_id)
        return [dict(row) for row in self.db.execute("SELECT * FROM current_requirement_facts WHERE project_id=? ORDER BY id",(project_id,))]

    def superseded(self,project_id):
        self._owner(project_id)
        return [dict(row) for row in self.db.execute("SELECT * FROM superseded_requirement_facts WHERE project_id=? ORDER BY id",(project_id,))]

    def changes(self,project_id,utterance_id):
        self._owner(project_id)
        return [dict(row) for row in self.db.execute("SELECT * FROM requirement_patches WHERE project_id=? AND utterance_id=? ORDER BY ordinal",(project_id,utterance_id))]

    def snapshot(self,project_id,revision=None):
        self._owner(project_id)
        if revision is None:
            row=self.db.execute("SELECT * FROM requirement_snapshots WHERE project_id=? ORDER BY revision DESC LIMIT 1",(project_id,)).fetchone()
        else:
            row=self.db.execute("SELECT * FROM requirement_snapshots WHERE project_id=? AND revision=?",(project_id,revision)).fetchone()
        return dict(row) if row else None

    def trace(self,project_id,fact_id):
        self._owner(project_id)
        row=self.db.execute("""SELECT f.id AS fact_id,f.utterance_id,f.supersedes_id,m.id AS mapping_id,m.field_key,
            m.normalized_value,m.confidence,m.ontology_version,u.id AS semantic_unit_id,u.unit_json,
            t.source_text,t.conversation_id,t.dialogue_acts
            FROM requirement_facts f JOIN requirement_mappings m ON m.id=f.mapping_id
            JOIN semantic_units u ON u.id=m.semantic_unit_id JOIN utterances t ON t.id=f.utterance_id
            WHERE f.project_id=? AND f.id=?""",(project_id,fact_id)).fetchone()
        return dict(row) if row else None

    def save_turn(self,project_id,conversation_id,request_key,expected_revision,semantic_batch,mappings,patches,dialogue_batch=None):
        self._owner(project_id)
        if not isinstance(request_key,str) or not request_key.strip():
            raise ValueError("request_key required")
        if type(expected_revision) is not int or expected_revision<0:
            raise ValueError("expected_revision must be a nonnegative integer")
        semantic_batch=SemanticUnitBatch.model_validate(semantic_batch)
        mappings=[MappingInput.model_validate(x) for x in mappings]
        patches=[PatchInput.model_validate(x) for x in patches]
        dialogue_batch=DialogueActBatch.model_validate(dialogue_batch) if dialogue_batch is not None else None
        if dialogue_batch and dialogue_batch.source_text != semantic_batch.source_text:
            raise ValueError("Dialogue and semantic source text differ")
        payload={"conversation":conversation_id,"semantic":semantic_batch.model_dump(),"mappings":[m.model_dump() for m in mappings],"patches":[p.model_dump() for p in patches],"dialogue":dialogue_batch.model_dump() if dialogue_batch else None}
        digest=hashlib.sha256(_json(payload).encode()).hexdigest()
        self.db.execute("SAVEPOINT requirement_turn")
        try:
            existing=self.db.execute("SELECT id,payload_hash FROM utterances WHERE project_id=? AND request_key=?",(project_id,request_key)).fetchone()
            if existing:
                if existing["payload_hash"] != digest:
                    raise ValueError("request_key was already used with different content")
                result=dict(self.db.execute("SELECT * FROM requirement_snapshots WHERE utterance_id=?",(existing["id"],)).fetchone())
                self.db.execute("RELEASE requirement_turn")
                return result
            latest=self.snapshot(project_id)
            if (latest["revision"] if latest else 0) != expected_revision:
                raise ValueError("Stale requirement revision; reload before applying patches")
            utterance=_id()
            self.db.execute("INSERT INTO utterances(id,project_id,conversation_id,request_key,payload_hash,source_text,dialogue_acts) VALUES (?,?,?,?,?,?,?)",(utterance,project_id,conversation_id,request_key,digest,semantic_batch.source_text,_json(payload["dialogue"])))
            units=[]
            for index,unit in enumerate(semantic_batch.units):
                uid=_id();units.append(uid)
                self.db.execute("INSERT INTO semantic_units VALUES (?,?,?,?,?)",(uid,project_id,utterance,index,_json(unit.model_dump())))
            mapping_ids=[]
            for mapping in mappings:
                if mapping.unit_index>=len(units) or mapping.field_key not in FIELDS:
                    raise ValueError("Unknown unit or ontology field")
                mid=_id();mapping_ids.append(mid)
                self.db.execute("INSERT INTO requirement_mappings VALUES (?,?,?,?,?,?,?,?)",(mid,project_id,utterance,units[mapping.unit_index],mapping.field_key,mapping.normalized_value,mapping.confidence,ONTOLOGY["version"]))
            # Every semantic unit must survive mapping, including UNMAPPED.
            if {m.unit_index for m in mappings} != set(range(len(units))):
                raise ValueError("Every semantic unit requires a mapping or UNMAPPED record")
            used=set()
            for index,patch in enumerate(patches):
                if patch.mapping_index>=len(mappings) or patch.mapping_index in used:
                    raise ValueError("Invalid or duplicate patch mapping")
                used.add(patch.mapping_index)
                mapping=mappings[patch.mapping_index];unit=semantic_batch.units[mapping.unit_index]
                if mapping.field_key=="UNMAPPED" or mapping.confidence<ONTOLOGY["mapping_confidence_threshold"]:
                    raise ValueError("Uncertain mappings cannot create state facts")
                before=None
                if patch.before_fact_id:
                    before=self.db.execute("SELECT * FROM requirement_facts WHERE id=? AND project_id=?",(patch.before_fact_id,project_id)).fetchone()
                    if before is None or self.db.execute("SELECT 1 FROM requirement_facts WHERE supersedes_id=?",(patch.before_fact_id,)).fetchone():
                        raise ValueError("Patch target does not exist or is already superseded")
                if patch.act=="ADD" and before is not None:
                    raise ValueError("ADD cannot supersede an existing fact")
                if patch.act in {"MODIFY","REMOVE","CONFIRM","PRIORITIZE","DEFER"} and before is None:
                    raise ValueError("This act requires an existing fact")
                if patch.act in {"REMOVE","MODIFY","CONFIRM","PRIORITIZE","DEFER","REJECT"} and unit.explicitness != "EXPLICIT":
                    raise ValueError("Tentative/inferred actions cannot change existing state")
                if patch.act=="DEFER" and unit.scope!="FUTURE":
                    raise ValueError("DEFER requires FUTURE scope")
                disposition={"REMOVE":"REMOVED","REJECT":"REJECTED"}.get(patch.act,"ACTIVE")
                fid=_id()
                self.db.execute("""INSERT INTO requirement_facts(id,project_id,utterance_id,mapping_id,supersedes_id,disposition,scope,explicitness,priority,polarity)
                    VALUES (?,?,?,?,?,?,?,?,?,?)""",(fid,project_id,utterance,mapping_ids[patch.mapping_index],patch.before_fact_id,disposition,unit.scope,unit.explicitness,unit.priority,unit.polarity))
                self.db.execute("INSERT INTO requirement_patches VALUES (?,?,?,?,?,?,?)",(_id(),project_id,utterance,index,patch.act,patch.before_fact_id,fid))
            # Materialize both effective state and unresolved/tentative heads.
            heads=[dict(row) for row in self.db.execute("SELECT f.*,m.field_key,m.normalized_value FROM requirement_facts f JOIN requirement_mappings m ON m.id=f.mapping_id WHERE f.project_id=? AND NOT EXISTS(SELECT 1 FROM requirement_facts n WHERE n.supersedes_id=f.id) ORDER BY f.id",(project_id,))]
            state={"facts":self.current(project_id),"heads":heads,"unmapped":[dict(row) for row in self.db.execute("SELECT * FROM requirement_mappings WHERE project_id=? AND (field_key='UNMAPPED' OR confidence<?) ORDER BY id",(project_id,ONTOLOGY["mapping_confidence_threshold"]))]}
            sid=_id()
            self.db.execute("INSERT INTO requirement_snapshots(id,project_id,utterance_id,revision,state_json) VALUES (?,?,?,?,?)",(sid,project_id,utterance,expected_revision+1,_json(state)))
            result=self.snapshot(project_id)
            self.db.execute("RELEASE requirement_turn")
            return result
        except Exception:
            self.db.execute("ROLLBACK TO requirement_turn")
            self.db.execute("RELEASE requirement_turn")
            raise
