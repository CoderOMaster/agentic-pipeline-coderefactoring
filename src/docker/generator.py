import os
from openai import OpenAI
from config import settings
from src.database.neo4j_client import Neo4jClient

class DockerfileGenerator:
    def __init__(self):
        self.db_client = Neo4jClient()
        self.driver = self.db_client.driver
        self.openai_client = OpenAI(api_key=settings.OPENAI_API_KEY)

    def get_deployment_files_info(self) -> tuple[str, list]:
        """Retrieve and format information about all deployment files."""
        query = """
        MATCH (f:File {needed_for_deployment: true})
        RETURN f.path AS path, f.summary AS summary
        """
        
        files_info = []
        with self.driver.session() as session:
            result = session.run(query)
            for record in result:
                file_info = {
                    "path": record["path"],
                    "summary": record["summary"]
                }
                files_info.append(file_info)
        
        formatted_info = "Files to be included in Docker image:\n\n"
        for file in files_info:
            formatted_info += f"File: {file['path']}\n"
            formatted_info += f"Summary: {file.get('summary', 'No summary available')}\n\n"
            
        return formatted_info, files_info

    def generate_dockerfile(self, files_info: str) -> str:
        """Generate a Dockerfile using OpenAI based on the files information."""
        try:
            prompt = f"""Generate a production-ready Dockerfile based on this repository analysis.

        Requirements:
        - Choose optimal base image (prefer slim/alpine variants for smaller size)
        - Install system dependencies and runtime requirements
        - Set appropriate working directory
        - Copy files efficiently (use .dockerignore principles - copy package files first, then source)
        - Configure proper user (avoid running as root)
        - Expose necessary ports
        - Set environment variables
        - Use multi-stage builds if applicable for build tools
        - Implement proper caching layers
        - Set appropriate entry point/startup command

        Repository Analysis:
        {files_info}

        Output only the Dockerfile content - no explanations, comments, or markdown formatting.
        """
            
            response = self.openai_client.chat.completions.create(
                model=settings.DEFAULT_OPENAI_MODEL,
                messages=[
                    {"role": "system", "content": "You are a Docker expert. Generate a Dockerfile based on the project files information."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.5
            )
            
            return response.choices[0].message.content.strip()
            
        except Exception as e:
            print(f"Error generating Dockerfile: {e}")
            return None

    def save_dockerfile(self, content: str, output_path: str = "Dockerfile"):
        """Save the generated Dockerfile to disk."""
        try:
            with open(output_path, 'w') as f:
                f.write(content)
            print(f"Dockerfile successfully generated at {output_path}")
        except Exception as e:
            print(f"Error saving Dockerfile: {e}")
    
    def generate(self, output_path: str = "Dockerfile"):
        """Generate and save the Dockerfile."""
        print("Analyzing project files...")
        files_info_str, files_info = self.get_deployment_files_info()
        
        if not files_info:
            print("No deployment files found.")
            return
            
        print(f"Found {len(files_info)} files marked for deployment.")
        print("Generating Dockerfile...")
        dockerfile_content = self.generate_dockerfile(files_info_str)
        
        if dockerfile_content:
            self.save_dockerfile(dockerfile_content, output_path)
            print("\nGenerated Dockerfile:")
            print("-" * 50)
            print(dockerfile_content)
            print("-" * 50)
    
    def close(self):
        self.db_client.close()
