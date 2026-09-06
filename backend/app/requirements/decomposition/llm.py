"""Reuse the project's OpenAI-compatible LangChain client, with typed output."""
import json
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from .prompts import EXTRACTION_PROMPT, VERIFIER_PROMPT
from .schema import ExtractorOutput, VerifierOutput

class LLMExtractor:
    def __init__(self,model,api_key,base_url):
        if not api_key: raise ValueError('Model API key is not configured')
        self.model=model
        self.client=ChatOpenAI(model=model,api_key=api_key,base_url=base_url,temperature=0,timeout=90,max_retries=1,extra_body={"thinking":{"type":"disabled"}} if model.startswith("deepseek-v4") else None)

    def extract(self,processed):
        chain=self.client.with_structured_output(ExtractorOutput,method='json_mode')
        return chain.invoke([SystemMessage(content=EXTRACTION_PROMPT+"\nReturn a JSON object matching this JSON Schema: "+json.dumps(ExtractorOutput.model_json_schema(),ensure_ascii=False)),HumanMessage(content=json.dumps({'raw_text':processed.raw_text,'normalized_text':processed.normalized_text},ensure_ascii=False))])

    def verify(self,raw_text,units):
        chain=self.client.with_structured_output(VerifierOutput,method='json_mode')
        return chain.invoke([SystemMessage(content=VERIFIER_PROMPT+"\nReturn a JSON object matching this JSON Schema: "+json.dumps(VerifierOutput.model_json_schema(),ensure_ascii=False)),HumanMessage(content=json.dumps({'raw_text':raw_text,'units':[u.model_dump() for u in units]},ensure_ascii=False))])
