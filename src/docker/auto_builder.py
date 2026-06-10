import asyncio
import os
import shutil
import json
import re
from typing import Dict, Any, Optional
from openai import AsyncOpenAI
from config import settings

class DockerAutoBuilder:
    """A class to clone repos, run repomix, generate Dockerfiles, and self-heal build issues."""

    def __init__(self):
        self.openai_api_key = settings.OPENAI_API_KEY
        if not self.openai_api_key:
            raise ValueError("OpenAI API key is required. Set OPENAI_API_KEY environment variable.")
        
        self.repo_dir = None
        self.max_healing_attempts = 3

    def _extract_and_request_env_vars(self, dockerfile_content: str, docker_run_command: str) -> (Dict[str, str], str):
        updated_docker_run_command = self._extract_and_request_env_vars_from_docker_run_command(docker_run_command)
        return {}, updated_docker_run_command

    def _extract_and_request_env_vars_from_docker_run_command(self, docker_run_command: str) -> str:
        env_pattern = re.compile(r"-e\s+([A-Za-z_][A-Za-z0-9_]*)=(\"[^\"]*\"|'[^']*'|[^\s]*)")
        found_envs = env_pattern.findall(docker_run_command)
        updated_docker_run_command = docker_run_command

        if found_envs:
            print("\n--- Docker Run Environment Variables ---")
            seen: Dict[str, str] = {}
            for key, placeholder in found_envs:
                if key not in seen:
                    seen[key] = placeholder

            for key, placeholder in seen.items():
                display_placeholder = placeholder if placeholder != "" else "(empty)"
                user_value = input(
                    f"Enter value for ENV '{key}' (press Enter to use: {display_placeholder}): "
                )

                if user_value != "":
                    updated_docker_run_command = re.sub(
                        rf"-e\s+{re.escape(key)}=(\"[^\"]*\"|'[^']*'|[^\s]*)",
                        f"-e {key}={user_value}",
                        updated_docker_run_command,
                        count=1,
                    )

        return updated_docker_run_command

    async def clone_repository(self, repo_url: str) -> str:
        """Clone a git repository and return the path to the cloned directory."""
        print(f"Cloning repository: {repo_url}")
        
        repo_name = repo_url.split('/')[-1].replace('.git', '')
        self.repo_dir = os.path.join(os.getcwd(), repo_name)

        if os.path.exists(self.repo_dir):
            print(f"Removing existing directory: {self.repo_dir}")
            shutil.rmtree(self.repo_dir)
        
        cmd = ["git", "clone", repo_url, self.repo_dir]
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await process.communicate()
        
        if process.returncode != 0:
            raise RuntimeError(f"Git clone failed: {stderr.decode('utf-8')}")
        
        print(f"Repository cloned to: {self.repo_dir}")
        return self.repo_dir

    async def run_repomix(self, repo_path: str) -> Dict[str, Any]:
        """Run repomix command on the cloned repository."""
        print(f"Running repomix on {repo_path}...")
        
        cmd = ["repomix"]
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

    async def generate_dockerfile(self, repo_summary_content: str) -> Dict[str, str]:
        """Use OpenAI to generate a Dockerfile and run command from the repo summary."""
        print("Generating Dockerfile using AI...")
        
        try:
            client = AsyncOpenAI(api_key=self.openai_api_key)
            prompt = f"""You are a Dockerfile expert. Analyze the following repository structure and contents to generate an optimal Dockerfile.

                Repository contents (from repomix):
                {repo_summary_content}

                Instructions:
                1. Analyze the programming language(s) and frameworks used.
                2. Identify the main application entry point.
                3. Determine required dependencies and build steps.
                4. Create a well-defined Dockerfile with updated dependencies.
                5. Wherever needed for ENVs, Variables, etc anything do add custom fake values to test properly.
                6. Also generate the docker run command to execute it properly, example: docker run -p 3000:3000 \
                                                                                 -e API_KEY=sk-placeholder \
                                                                                 sample_image

                7. Docker image name should be 'sample_image' always. Port Number should be random. Do not define any ENV/ARG inside Dockerfile. Only keep them during docker run command.
                Provide ONLY the output in JSON format with two keys: 'dockerfile' and 'docker_run_command'.

                Example:
                ```json
                {{
                    "dockerfile": "<dockerfile content>",
                    "docker_run_command": "<docker run command>"
                }}
                ```
                """
            response = await client.chat.completions.create(
                model=settings.DEFAULT_OPENAI_MODEL,
                messages=[
                    {"role": "system", "content": "You are a Dockerfile expert. Return only valid Dockerfile content along with the docker run command to execute it properly in JSON format."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.1,
                response_format={"type": "json_object"}
            )
            
            response_content = response.choices[0].message.content.strip()
            try:
                if response_content.startswith("```json") and response_content.endswith("```"):
                    response_content = response_content[len("```json"): -len("```")].strip()

                docker_info = json.loads(response_content)
                dockerfile_content = docker_info.get("dockerfile")
                docker_run_command = docker_info.get("docker_run_command")

                if not dockerfile_content or not docker_run_command:
                    raise ValueError("Missing 'dockerfile' or 'docker_run_command' in AI response.")

                return {
                    "dockerfile": dockerfile_content,
                    "docker_run_command": docker_run_command,
                }
            except (json.JSONDecodeError, ValueError) as e:
                print(f"Failed to parse AI response: {e}")
                raise
            
        except Exception as e:
            print(f"Dockerfile generation failed: {str(e)}")
            raise

    async def build_docker_image(self, repo_path: str) -> Dict[str, Any]:
        """Build Docker image and return build result."""
        cmd = ["docker", "build", "-t", "sample_image", "."]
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

    async def run_docker_image(self, command_str: str, repo_path: str) -> Dict[str, Any]:
        """Run Docker container using the provided docker run command string."""
        print("Running Docker container...")

        process = await asyncio.create_subprocess_exec(
            "bash", "-lc", command_str,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=repo_path,
        )

        stdout_lines: list[str] = []
        stderr_lines: list[str] = []

        async def _pipe_stream(reader: asyncio.StreamReader, collect: list[str], prefix: str = ""):
            try:
                async for line in reader:
                    text = line.decode('utf-8', errors='ignore').rstrip()
                    collect.append(text)
                    if prefix:
                        print(f"{prefix}{text}", flush=True)
                    else:
                        print(text, flush=True)
            except Exception as e:
                collect.append(f"[stream error] {e}")

        stdout_task = asyncio.create_task(_pipe_stream(process.stdout, stdout_lines))
        stderr_task = asyncio.create_task(_pipe_stream(process.stderr, stderr_lines, prefix="[stderr] "))

        returncode = await process.wait()
        await asyncio.gather(stdout_task, stderr_task)

        return {
            "returncode": returncode,
            "stdout": "\n".join(stdout_lines),
            "stderr": "\n".join(stderr_lines),
        }

    async def self_heal_dockerfile(self, dockerfile_content: str, build_errors: str) -> str:
        """Use AI to fix Dockerfile based on build errors."""
        print("Attempting to self-heal Dockerfile...")
        
        try:
            client = AsyncOpenAI(api_key=self.openai_api_key)            
            prompt = f"""You are a Dockerfile expert. The following Dockerfile failed to build with these errors, your task is to provide an updated working Dockerfile:

            BUILD ERRORS:
            {build_errors}

            CURRENT DOCKERFILE:
            {dockerfile_content}

            Please analyze the errors and update the Dockerfile accordingly so that we can successfully build/run the image.
            Provide updated Dockerfile without any markdown formatting or explanations."""
                                
            response = await client.chat.completions.create(
                model=settings.DEFAULT_OPENAI_MODEL,
                messages=[
                    {"role": "system", "content": "You are a Dockerfile expert. The following Dockerfile failed to build with these errors, your task is to provide an updated working Dockerfile."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.5,
            )
            
            corrected_dockerfile = response.choices[0].message.content.strip()
            
            if corrected_dockerfile.startswith('```'):
                lines = corrected_dockerfile.split('\n')
                if lines[0].startswith('```'):
                    lines = lines[1:]
                if lines[-1].startswith('```'):
                    lines = lines[:-1]
                corrected_dockerfile = '\n'.join(lines)
            
            return corrected_dockerfile
            
        except Exception as e:
            print(f"Self-healing failed: {str(e)}")
            return dockerfile_content

    async def cleanup(self):
        pass

    async def run_full_workflow(self, repo_url: str) -> Dict[str, Any]:
        """Run the complete workflow: clone, repomix, generate dockerfile, build, and self-heal."""
        results = {
            "success": False,
            "repo_path": None,
            "dockerfile_path": None,
            "docker_run_command": None,
            "build_successful": False,
            "run_successful": False,
            "healing_attempts": 0,
            "final_dockerfile": None,
            "errors": []
        }
        
        try:
            repo_path = await self.clone_repository(repo_url)
            results["repo_path"] = repo_path
            
            repomix_result = await self.run_repomix(repo_path)
            if repomix_result['returncode'] != 0:
                raise RuntimeError(f"Repomix failed: {repomix_result['stderr']}")
            
            repomix_output_path = os.path.join(repo_path, "repomix-output.xml")
            if not os.path.exists(repomix_output_path):
                raise FileNotFoundError("repomix-output.xml not found")
            
            with open(repomix_output_path, "r", encoding='utf-8') as f:
                repo_summary = f.read()
            
            docker_info = await self.generate_dockerfile(repo_summary)
            dockerfile_content = docker_info["dockerfile"]
            docker_run_command = docker_info["docker_run_command"]

            _, updated_docker_run_command = self._extract_and_request_env_vars(
                dockerfile_content,
                docker_run_command
            )
            docker_run_command = updated_docker_run_command
            
            dockerfile_path = os.path.join(repo_path, "Dockerfile")
            
            with open(dockerfile_path, "w", encoding='utf-8') as f:
                f.write(dockerfile_content)
            
            results["dockerfile_path"] = dockerfile_path
            results["final_dockerfile"] = dockerfile_content
            results["docker_run_command"] = docker_run_command
            print(f"Initial Dockerfile saved to: {dockerfile_path}")
            
            for attempt in range(self.max_healing_attempts + 1):
                print(f"\n--- Build Attempt {attempt + 1} ---")
                
                build_result = await self.build_docker_image(repo_path)
                
                if build_result['returncode'] == 0:
                    print("Docker build successful!")
                    results["build_successful"] = True
                    results["success"] = True
                    break
                else:
                    print(f"Docker build failed (attempt {attempt + 1}):")
                    results["errors"].append(build_result['stderr'])
                    
                    if attempt < self.max_healing_attempts:
                        results["healing_attempts"] += 1
                        dockerfile_content = await self.self_heal_dockerfile(
                            dockerfile_content,
                            build_result['stderr']
                        )
                        
                        with open(dockerfile_path, "w", encoding='utf-8') as f:
                            f.write(dockerfile_content)
                        
                        results["final_dockerfile"] = dockerfile_content
                        print(f"Healed Dockerfile applied in-place at: {dockerfile_path}")
                    else:
                        print("Maximum healing attempts reached. Build failed.")
                        break
            
            if results["build_successful"] and docker_run_command:
                run_result = await self.run_docker_image(docker_run_command, repo_path)
                if run_result['returncode'] == 0:
                    print("Docker run successful!")
                    results["run_successful"] = True
                else:
                    print("Docker run failed:")
                    results["errors"].append(run_result['stderr'])

            if results["build_successful"]:
                results["success"] = results["run_successful"] if docker_run_command else True

            return results
            
        except Exception as e:
            results["errors"].append(str(e))
            print(f"Workflow failed: {e}")
            return results
