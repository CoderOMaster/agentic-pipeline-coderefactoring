import json
from openai import OpenAI
from config import settings
from src.database.neo4j_client import Neo4jClient

class MapperAgent:
    def __init__(self):
        self.client = OpenAI(api_key=settings.OPENAI_API_KEY)

    def run(self, batch_data: dict, file_summaries_subset: list) -> dict:
        prompt = f"""
        Given the following batch and corresponding file summaries, classify each file as better suited for Lambda or Microservice.

        Batch data:
        {json.dumps(batch_data, indent=2)}

        File summaries:
        {json.dumps(file_summaries_subset, indent=2)}

        Output strictly in JSON format:
        {{
          "batch_id": "{batch_data.get('batch_id', 'unknown')}",
          "file_mappings": [
            {{"path": "src/utils/helpers.py", "recommendation": "lambda", "reason": "Stateless utility"}},
            {{"path": "src/utils/logger.py", "recommendation": "lambda", "reason": "Stateless utility"}}
          ]
        }}
        """
        response = self.client.chat.completions.create(
            model=settings.DEFAULT_OPENAI_MODEL,
            messages=[
                {"role": "system", "content": "You are a software architecture planner."},
                {"role": "user", "content": prompt}
            ],
            response_format={"type": "json_object"}
        )
        try:
            return json.loads(response.choices[0].message.content)
        except Exception as e:
            print(f"Error parsing MapperAgent JSON response: {e}")
            return {"batch_id": batch_data.get("batch_id"), "file_mappings": []}

def map_batch_recommendations(batch_plan_path: str, dry_run: bool = True):
    """Load batch plan, retrieve file summaries from Neo4j, map recommendations, and update Neo4j."""
    db_client = Neo4jClient()
    mapper = MapperAgent()
    
    try:
        with open(batch_plan_path, "r") as f:
            plan_data = json.load(f)
    except Exception as e:
        print(f"Error reading plan data from {batch_plan_path}: {e}")
        return
        
    for batch in plan_data.get("batches", []):
        file_paths = batch.get("files", [])
        if not file_paths:
            continue
            
        # Retrieve subset from Neo4j
        subset = db_client.get_summaries_for_files(file_paths)
        
        # Run AI mapping
        mapping = mapper.run(batch, subset)
        print(f"Processed {batch.get('batch_id')} -> {len(mapping.get('file_mappings', []))} files mapped.")
        
        if not dry_run:
            db_client.update_recommendations(mapping.get("file_mappings", []))
            print("Neo4j database updated with recommendations.")
            
    db_client.close()
