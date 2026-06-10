import os
import asyncio
import shutil
from typing import Dict, Any, Optional
from openai import AsyncOpenAI
from agno.agent import Agent
from agno.models.openai import OpenAIChat
from agno.tools.shell import ShellTools

from config import settings
from src.database.neo4j_client import KnowledgeGraphClient
from src.utils.tracing import observe

class DockerSelfHealer:
    def __init__(self, max_healing_attempts: int = 3):
        self.openai_api_key = settings.OPENAI_API_KEY
        if not self.openai_api_key:
            raise ValueError("OpenAI API key is required. Set OPENAI_API_KEY environment variable.")
        
        self.max_healing_attempts = max_healing_attempts
        self.client = AsyncOpenAI(api_key=self.openai_api_key)
        self.kg_client = KnowledgeGraphClient()

    async def build_docker_image(self, repo_path: str, tag: str = "sample_image") -> Dict[str, Any]:
        """Build Docker image and return build result."""
        cmd = ["docker", "build", "-t", tag, "."]
        
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=repo_path
        )
        
        stdout, stderr = await process.communicate()
        
        return {
            "returncode": process.returncode,
            "stdout": stdout.decode('utf-8', errors='ignore'),
            "stderr": stderr.decode('utf-8', errors='ignore')
        }

    async def self_heal_dockerfile(self, dockerfile_content: str, build_errors: str) -> str:
        """Use AI agent to fix Dockerfile based on build errors."""
        print("Attempting to self-heal Dockerfile...")
        
        try:
            prompt = f"""You are a Dockerfile expert. The following Dockerfile failed to build with these errors, your task is to provide an updated working Dockerfile:

            BUILD ERRORS:
            {build_errors}

            CURRENT DOCKERFILE:
            {dockerfile_content}
          
            Please analyze the errors and update the Dockerfile accordingly so that we can successfully build/run the image.
            You are also provided with cypher tools to retrieve file contents and file summaries to cross check if required dependencies are present or not which you can use to edit your Dockerfile accordingly.
            You are also provided with shell tools which you can use to run commands inside "ai-chatbot-framework" directory to cross check if required dependencies are present or not which you can use to edit your Dockerfile accordingly. (USE THIS EXTENSIVELY)
            You can also use shell tools to find package.json, .md files, .txt files and .env files which can also help you assist in better dockferfile healing.
            Provide updated Dockerfile without any markdown formatting or explanations."""
                                
            # We map model to a valid one from settings
            agent = Agent(
                model=OpenAIChat(id=settings.DEFAULT_OPENAI_MODEL),
                instructions=prompt,
                tools=[
                    self.kg_client.retrieve_file_contents,
                    self.kg_client.retrieve_file_llm_summary,
                    ShellTools(),
                ],
            )   
            response = agent.run("Fix the Dockerfile based on build errors and Return only Dockerfile content and nothing else.")
            
            corrected_dockerfile = ""
            if hasattr(response, 'content'):
                corrected_dockerfile = response.content
            else:
                corrected_dockerfile = str(response)
          
            if corrected_dockerfile.startswith('```'):
                lines = corrected_dockerfile.split('\n')
                if lines[0].startswith('```'):
                    lines = lines[1:]
                if lines and lines[-1].startswith('```'):
                    lines = lines[:-1]
                corrected_dockerfile = '\n'.join(lines)
            
            return corrected_dockerfile.strip()
            
        except Exception as e:
            print(f"Self-healing failed: {str(e)}")
            return dockerfile_content

    async def cleanup(self):
        """Clean up any resources."""
        await self.client.close()
        self.kg_client.close()

    @observe(name="docker_self_healer.run_full_workflow", type="agent")
    async def run_full_workflow(self, repo_path: str) -> Dict[str, Any]:
        """Run the complete workflow: build Docker image and self-heal if needed."""
        results = {
            "success": False,
            "repo_path": repo_path,
            "dockerfile_path": os.path.join(repo_path, "Dockerfile"),
            "build_successful": False,
            "healing_attempts": 0,
            "final_dockerfile": None,
            "errors": []
        }
        
        try:
            docker_path = results["dockerfile_path"]
            if not os.path.exists(docker_path):
                raise FileNotFoundError(f"Dockerfile not found at {docker_path}")
                
            with open(docker_path, "r", encoding='utf-8') as f:
                dockerfile_content = f.read()
            
            for attempt in range(self.max_healing_attempts + 1):
                print(f"\n--- Build Attempt {attempt + 1}/{self.max_healing_attempts + 1} ---")
                
                build_result = await self.build_docker_image(repo_path)
                
                if build_result['returncode'] == 0:
                    print("✅ Docker build successful!")
                    results["build_successful"] = True
                    results["success"] = True
                    results["final_dockerfile"] = dockerfile_content
                    break
                else:
                    print(f"❌ Docker build failed (attempt {attempt + 1}):")
                    results["errors"].append(build_result['stderr'])
                    
                    if attempt < self.max_healing_attempts:
                        results["healing_attempts"] += 1
                        print(f"\n🔄 Attempting to heal Dockerfile (attempt {results['healing_attempts']})...")
                        
                        dockerfile_content = await self.self_heal_dockerfile(
                            dockerfile_content,
                            build_result['stderr']
                        )
                        
                        with open(docker_path, "w", encoding='utf-8') as f:
                            f.write(dockerfile_content)
                        
                        print(f"✅ Healed Dockerfile applied in-place at: {docker_path}")
                    else:
                        print("❌ Maximum healing attempts reached. Build failed.")
                        results["final_dockerfile"] = dockerfile_content
                        break

            return results
            
        except Exception as e:
            error_msg = str(e)
            print(f"❌ Error: {error_msg}")
            results["errors"].append(error_msg)
            return results
