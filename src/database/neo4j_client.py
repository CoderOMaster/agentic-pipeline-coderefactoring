import os
from neo4j import GraphDatabase
from config import settings

class Neo4jClient:
    def __init__(self):
        self.driver = GraphDatabase.driver(
            settings.NEO4J_URI,
            auth=(settings.NEO4J_USER, settings.NEO4J_PASSWORD)
        )

    def get_summaries_for_files(self, file_paths):
        query = """
        MATCH (f:File)
        WHERE f.path IN $paths
        RETURN f.path AS path, f.summary AS summary
        """
        with self.driver.session() as session:
            result = session.run(query, paths=file_paths)
            return [record.data() for record in result]

    def update_recommendations(self, mappings):
        with self.driver.session() as session:
            for m in mappings:
                session.run(
                    """
                    MATCH (f:File {path: $path})
                    SET f.recommendation = $rec,
                        f.reason = $reason
                    """,
                    path=m["path"], rec=m["recommendation"], reason=m["reason"]
                )

    def close(self):
        self.driver.close()


class KnowledgeGraphClient:
    """Class to expose Neo4j queries as tools for LLM agents (e.g. self-healing agent)."""
    
    def __init__(self):
        self.client = Neo4jClient()

    def retrieve_file_contents(self, file_path: str) -> str:
        """Retrieve the exact code content of a file from the Knowledge Graph.
        
        Args:
            file_path: Relative path of the file from the workspace root.
        """
        query = """
        MATCH (f:File {path: $path})
        RETURN f.content AS content
        """
        try:
            with self.client.driver.session() as session:
                result = session.run(query, path=file_path)
                record = result.single()
                if record and record["content"]:
                    return record["content"]
                
                # Fallback: try reading from local disk if Neo4j does not have content
                local_path = os.path.join(settings.BASE_WORKSPACE, file_path)
                if os.path.exists(local_path):
                    with open(local_path, 'r', encoding='utf-8') as f:
                        return f.read()
                return f"File content not found in graph or disk for: {file_path}"
        except Exception as e:
            return f"Error retrieving file content: {str(e)}"

    def retrieve_file_llm_summary(self, file_path: str) -> str:
        """Retrieve the deployment-specific technical summary of a file from the Knowledge Graph.
        
        Args:
            file_path: Relative path of the file from the workspace root.
        """
        query = """
        MATCH (f:File {path: $path})
        RETURN f.summary AS summary
        """
        try:
            with self.client.driver.session() as session:
                result = session.run(query, path=file_path)
                record = result.single()
                if record and record["summary"]:
                    return record["summary"]
                return f"No summary found in graph for: {file_path}"
        except Exception as e:
            return f"Error retrieving file summary: {str(e)}"
            
    def close(self):
        self.client.close()
