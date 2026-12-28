import os,json
from pathlib import Path
import pytest
from tests.networkle.e2e.test_05_ai_analysis import _analyze_note

@pytest.mark.real_taskiq
@pytest.mark.skipif(not os.environ.get("LAB"), reason="Requires the local Gemma lab and its recorded requests")
@pytest.mark.timeout(140)
async def test_real_model_draft(networkle_client,mock_llm_redis,auth_headers_system):
    d=Path(os.environ['LAB'])
    known=d/"context-analyze_known.json"
    payload=json.loads((known if known.exists() else d/"live-analyze_known.json").read_text())
    text=json.load(open(d/"analyze_known.json"))["body"]["messages"][-1]["content"]
    async def create(kind,name):
        response=await networkle_client.post("/networkle/api/v1/entities",json={"entity_type":kind,"name":name,"description":text,"namespace":"default"},headers=auth_headers_system)
        assert response.status_code in {200,201}, response.text[:300]
        return response.json()["entity_id"]
    anna=await create("contact","Анна Орлова")
    note=await create("note","Итоги встречи")
    _,response=await _analyze_note(networkle_client,auth_headers_system,note,mock_llm_redis=mock_llm_redis,mock_responses=[{"type":"text","content":json.dumps(payload,ensure_ascii=False)}],mentioned_entity_ids=[anna])
    result=response.json()
    names=[x["name"] for x in result['entities']]
    mapping=result["known_entity_id_map"]
    links=result["relationships"]
    print("SAVED",names,"KNOWN",anna in mapping.values(),"EDGES",[(x["relationship_type"],mapping.get(x["source_draft_entity_id"])==anna,mapping.get(x["target_draft_entity_id"])==anna) for x in links],flush=True)
    assert 'Анна Орлова' not in names and 'Маяк' in names and 'Север' in names
    assert anna in mapping.values()
    assert any(mapping.get(x["source_draft_entity_id"])==anna for x in links)
