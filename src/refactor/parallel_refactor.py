import os
import json
from pathlib import Path
from typing import List, Dict, Any, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed
from openai import OpenAI
from config import settings
from src.database.neo4j_client import Neo4jClient

class CodeRefactorer:
    """
    Refactors code based on deployment analysis stored in Neo4j knowledge graph.
    """
    
    def __init__(self, uri: str = None, user: str = None, password: str = None):
        self.db_client = Neo4jClient()
        self.driver = self.db_client.driver
        self.client = OpenAI(api_key=settings.OPENAI_API_KEY)
    
    def get_files_for_refactoring(self, repo_name: str, 
                                   deployment_types: Optional[List[str]] = None,
                                   min_complexity: Optional[str] = None):
        """Query Neo4j to get files that need refactoring."""
        with self.driver.session() as session:
            if '/' in repo_name:
                path_parts = repo_name.split('/')
                repo_name = path_parts[0]
                dir_path = '/'.join(path_parts[1:])
                
                query = """
                MATCH (r:Repository {name: $repo_name})-[:HAS_ROOT]->(root)
                WITH r, root
                MATCH path = (root)-[:CONTAINS*0..]->(d:Directory {path: $dir_path})
                WITH r, d
                MATCH (d)-[:CONTAINS*0..1]->(f:File)
                WHERE f.deployment_type IS NOT NULL
                """
                params = {"repo_name": repo_name, "dir_path": dir_path}
            else:
                query = """
                MATCH (r:Repository {name: $repo_name})-[:HAS_ROOT]->()-[:CONTAINS*0..]->
                      (d:Directory)-[:CONTAINS]->(f:File)
                WHERE f.deployment_type IS NOT NULL
                """
                params = {"repo_name": repo_name}
            
            if deployment_types:
                query += " AND f.deployment_type IN $deployment_types"
                params["deployment_types"] = deployment_types
            
            if min_complexity:
                complexity_order = ['Low', 'Medium', 'High']
                min_idx = complexity_order.index(min_complexity)
                allowed = complexity_order[min_idx:]
                query += " AND f.migration_complexity IN $complexities"
                params["complexities"] = allowed
            
            query += """
            RETURN f.path as file_path,
                   f.name as file_name,
                   f.language as language,
                   f.content as content,
                   f.deployment_type as deployment_type,
                   f.migration_complexity as migration_complexity,
                   f.estimated_hours as estimated_hours,
                   f.external_packages as external_packages,
                   f.internal_imports as internal_imports,
                   f.external_services as external_services,
                   f.requires_filesystem as requires_filesystem,
                   f.requires_state_management as requires_state_management,
                   f.lambda_blockers as lambda_blockers,
                   f.required_lambda_layers as required_lambda_layers,
                   f.container_dependencies as container_dependencies,
                   f.refactored as already_refactored
            ORDER BY f.migration_complexity, f.estimated_hours
            """
            
            result = session.run(query, params)
            files = []
            
            for record in result:
                file_data = dict(record)
                
                json_fields = [
                    'external_packages', 'internal_imports', 'external_services',
                    'lambda_blockers', 'required_lambda_layers', 'container_dependencies'
                ]
                
                for field in json_fields:
                    if file_data.get(field):
                        try:
                            file_data[field] = json.loads(file_data[field])
                        except:
                            file_data[field] = []
                
                files.append(file_data)
            
            return files
    
    def refactor_file(self, file_data: Dict[str, Any]) -> Dict[str, Any]:
        """Refactor a single file based on its analysis data."""
        try:
            deployment_type = file_data.get('deployment_type', 'Keep_Monolith')
            
            if deployment_type == 'Keep_Monolith':
                return {
                    'file_path': file_data['file_path'],
                    'refactored': False,
                    'reason': 'No refactoring needed - keeping as monolith'
                }
            
            prompt = self._build_refactoring_prompt(file_data, deployment_type)
            
            response = self.client.chat.completions.create(
                model=settings.DEFAULT_OPENAI_MODEL,
                messages=[
                    {
                        "role": "system",
                        "content": "You are an expert in refactoring code for cloud deployment. You maintain the original programming language and logic while adapting for Lambda or microservice architecture."
                    },
                    {
                        "role": "user",
                        "content": prompt
                    }
                ],
                response_format={"type": "json_object"}
            )
            
            result = json.loads(response.choices[0].message.content)
            
            return {
                'file_path': file_data['file_path'],
                'file_name': file_data['file_name'],
                'refactored': True,
                'deployment_type': deployment_type,
                'refactored_code': result.get('refactored_code', ''),
                'dockerfile': result.get('dockerfile', ''),
                'requirements_txt': result.get('requirements_txt', ''),
                'deployment_config': result.get('deployment_config', {}),
                'kubernetes_manifest': result.get('kubernetes_manifest', ''),
                'terraform_config': result.get('terraform_config', ''),
                'migration_notes': result.get('migration_notes', ''),
                'breaking_changes': result.get('breaking_changes', []),
                'original_complexity': file_data.get('migration_complexity', 'Unknown'),
                'original_estimate': file_data.get('estimated_hours', 0)
            }
            
        except Exception as e:
            print(f"Error refactoring file {file_data.get('file_path', 'unknown')}: {e}")
            return {
                'file_path': file_data.get('file_path', 'unknown'),
                'refactored': False,
                'error': str(e)
            }
    
    def _build_refactoring_prompt(self, file_data: Dict[str, Any], deployment_type: str) -> str:
        if deployment_type == 'Lambda':
            prompt = f"""Refactor this code for AWS Lambda deployment.

        **File:** {file_data['file_name']}
        **Language:** {file_data['language']} (DO NOT change the language)

        **Original Code:**
        ```
        {file_data['content']}
        ```

        **Requirements:**
        - Create Lambda handler: `def lambda_handler(event, context)`
        - Use environment variables for config
        - Add CloudWatch logging (structured, not print)
        - Handle timeouts gracefully
        - Initialize resources outside handler (cold start optimization)
        - Remove filesystem dependencies (use S3/DynamoDB)
        - Return API Gateway compatible responses

        **Dependencies:**
        - External: {', '.join(file_data.get('external_packages', []))}
        - Internal: {', '.join(file_data.get('internal_imports', []))}
        - Blockers: {', '.join(file_data.get('lambda_blockers', []))}
        - Required Layers: {', '.join(file_data.get('required_lambda_layers', []))}

        **Output JSON:**
        {{
            "refactored_code": "complete working code in {file_data['language']}",
            "requirements_txt": "pinned dependencies",
            "deployment_config": {{
                "lambda_config": {{
                    "runtime": "runtime version",
                    "handler": "module.lambda_handler",
                    "timeout": 300,
                    "memory": 1024,
                    "environment_variables": {{}},
                    "iam_permissions": [],
                    "layers": []
                }}
            }},
            "terraform_config": "Lambda + API Gateway terraform",
            "migration_notes": "deployment steps",
            "breaking_changes": ["list changes"]
        }}"""
        else:
            prompt = f"""Refactor this code as a microservice for Kubernetes/Fargate.

        **File:** {file_data['file_name']}
        **Language:** {file_data['language']} (DO NOT change the language)

        **Original Code:**
        ```
        {file_data['content']}
        ```

        **Requirements:**
        - Create REST API with FastAPI/Flask
        - Add /health and /readiness endpoints
        - Use environment variables
        - Structured JSON logging
        - Handle SIGTERM gracefully
        - Connection pooling for databases
        - Prometheus metrics (optional)

        **Dependencies:**
        - External: {', '.join(file_data.get('external_packages', []))}
        - Internal: {', '.join(file_data.get('internal_imports', []))}
        - Container Deps: {', '.join(file_data.get('container_dependencies', []))}

        **Output JSON:**
        {{
            "refactored_code": "complete working code in {file_data['language']}",
            "dockerfile": "multi-stage optimized Dockerfile",
            "requirements_txt": "pinned dependencies",
            "deployment_config": {{
                "kubernetes_config": {{
                    "replicas": 3,
                    "cpu_request": "500m",
                    "memory_request": "512Mi",
                    "port": 8000,
                    "environment_variables": {{}}
                }}
            }},
            "terraform_config": "EKS/ECS terraform",
            "migration_notes": "deployment steps",
            "breaking_changes": ["list changes"]
        }}"""
        return prompt
    
    def refactor_batch(self, repo_name: str, 
                       deployment_types: Optional[List[str]] = None,
                       min_complexity: Optional[str] = None,
                       max_workers: int = 5,
                       limit: Optional[int] = None) -> Dict[str, Any]:
        print(f"Querying Neo4j for files to refactor from repo: {repo_name}")
        files = self.get_files_for_refactoring(repo_name, deployment_types, min_complexity)
        
        if limit:
            files = files[:limit]
        
        if not files:
            print("No files found matching criteria")
            return {'results': [], 'summary': {}}
        
        print(f"Found {len(files)} files to refactor")
        print(f"Starting parallel refactoring with {max_workers} workers...")
        
        results = []
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_file = {
                executor.submit(self.refactor_file, file_data): file_data 
                for file_data in files
            }
            
            completed = 0
            for future in as_completed(future_to_file):
                completed += 1
                file_data = future_to_file[future]
                try:
                    result = future.result()
                    results.append(result)
                    status = "✓" if result.get('refactored') else "✗"
                    print(f"[{completed}/{len(files)}] {status} {file_data['file_name']}")
                except Exception as e:
                    print(f"[{completed}/{len(files)}] ✗ {file_data['file_name']}: {e}")
                    results.append({
                        'file_path': file_data['file_path'],
                        'refactored': False,
                        'error': str(e)
                    })
        
        summary = self._generate_summary(results)
        return {
            'results': results,
            'summary': summary
        }
    
    def _generate_summary(self, results: List[Dict[str, Any]]) -> Dict[str, Any]:
        summary = {
            'total_files': len(results),
            'successfully_refactored': sum(1 for r in results if r.get('refactored')),
            'failed': sum(1 for r in results if not r.get('refactored')),
            'lambda_functions': sum(1 for r in results if r.get('deployment_type') == 'Lambda'),
            'microservices': sum(1 for r in results if r.get('deployment_type') == 'Microservice'),
            'hybrid': sum(1 for r in results if r.get('deployment_type') == 'Hybrid'),
            'total_estimated_hours': sum(r.get('original_estimate', 0) for r in results),
            'by_complexity': {
                'Low': sum(1 for r in results if r.get('original_complexity') == 'Low'),
                'Medium': sum(1 for r in results if r.get('original_complexity') == 'Medium'),
                'High': sum(1 for r in results if r.get('original_complexity') == 'High')
            }
        }
        return summary
    
    def update_neo4j_with_refactoring(self, results: List[Dict[str, Any]]):
        with self.driver.session() as session:
            for result in results:
                if not result.get('refactored'):
                    continue
                
                session.run(
                    """
                    MATCH (f:File {path: $file_path})
                    SET f.refactored = true,
                        f.refactored_code = $refactored_code,
                        f.breaking_changes = $breaking_changes,
                        f.migration_notes = $migration_notes,
                        f.refactored_at = datetime()
                    """,
                    {
                        'file_path': result['file_path'],
                        'refactored_code': result.get('refactored_code', ''),
                        'breaking_changes': json.dumps(result.get('breaking_changes', [])),
                        'migration_notes': result.get('migration_notes', '')
                    }
                )
        
        print(f"Updated {len([r for r in results if r.get('refactored')])} files in Neo4j")
    
    def close(self):
        self.db_client.close()
