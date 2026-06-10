import json
from pathlib import Path
from typing import Dict, List, Any
from src.database.neo4j_client import Neo4jClient
from src.utils.tracing import observe
from src.kg_pipeline.extractor import (
    CodeEntity, CodeRelationship, LanguageDetector, 
    UniversalExtractor, analyze_file_for_deployment,
    analyze_deployment_architecture
)

class UniversalGraphBuilder:
    def __init__(self):
        self.db_client = Neo4jClient()
        self.driver = self.db_client.driver
        self._setup_constraints()
    
    def _setup_constraints(self):
        """Create Neo4j constraints and indexes"""
        constraints = [
            "CREATE CONSTRAINT unique_entity_name IF NOT EXISTS FOR (e:CodeEntity) REQUIRE e.qualified_name IS UNIQUE",
            "CREATE INDEX entity_name_idx IF NOT EXISTS FOR (e:CodeEntity) ON (e.name)",
            "CREATE INDEX entity_type_idx IF NOT EXISTS FOR (e:CodeEntity) ON (e.entity_type)",
            "CREATE INDEX entity_language_idx IF NOT EXISTS FOR (e:CodeEntity) ON (e.language)",
            "CREATE INDEX file_path_idx IF NOT EXISTS FOR (f:File) ON (f.path)",
            "CREATE INDEX file_name_idx IF NOT EXISTS FOR (f:File) ON (f.name)",
            "CREATE INDEX file_needed_for_deployment_idx IF NOT EXISTS FOR (f:File) ON (f.needed_for_deployment)",
            "CREATE CONSTRAINT directory_path IF NOT EXISTS FOR (d:Directory) REQUIRE d.path IS UNIQUE",
            "CREATE INDEX directory_name_idx IF NOT EXISTS FOR (d:Directory) ON (d.name)",
            "CREATE INDEX directory_repo_idx IF NOT EXISTS FOR (d:Directory) ON (d.repo)"
        ]
            
        with self.driver.session() as session:
            for constraint in constraints:
                try:
                    session.run(constraint)
                except Exception:
                    pass  # May already exist
    
    def run_query(self, query: str, parameters: Dict = None):
        """Execute a Neo4j query"""
        with self.driver.session() as session:
            try:
                result = session.run(query, parameters or {})
                result.consume()
            except Exception as e:
                print(f"Error executing query: {e}")
                raise
    
    def create_repository_node(self, repo_name: str):
        """Create repository node"""
        self.run_query(
            "MERGE (r:Repository {name: $name})",
            {"name": repo_name}
        )

    def create_directory_structure(self, repo_name: str, file_path: Path, base_dir: Path) -> str:
        """Create directory nodes and relationships for the given file path."""
        repo_root = base_dir / repo_name
        try:
            relative_path = file_path.relative_to(repo_root)
        except ValueError:
            relative_path = Path(file_path.name)
            
        if not relative_path.parent.parts:
            return repo_name
            
        parent_dir = repo_name
        current_path = Path(repo_name)
        
        for part in relative_path.parent.parts:
            current_path = current_path / part
            
            self.run_query(
                """
                MERGE (d:Directory {path: $path})
                ON CREATE SET d.name = $name, d.repo = $repo
                RETURN d
                """,
                {
                    "path": str(current_path),
                    "name": part,
                    "repo": repo_name
                }
            )
            
            if parent_dir != repo_name:
                self.run_query(
                    """
                    MATCH (parent:Directory {path: $parent_path})
                    MATCH (child:Directory {path: $child_path})
                    MERGE (parent)-[:CONTAINS]->(child)
                    """,
                    {
                        "parent_path": parent_dir,
                        "child_path": str(current_path)
                    }
                )
            else:
                self.run_query(
                    """
                    MATCH (r:Repository {name: $repo})
                    MATCH (d:Directory {path: $dir_path})
                    MERGE (r)-[:CONTAINS]->(d)
                    """,
                    {
                        "repo": repo_name,
                        "dir_path": str(current_path)
                    }
                )
                
            parent_dir = str(current_path)
            
        return parent_dir

    def create_file_node_batch(self, repo_name: str, file_paths: List[str], languages: List[str], module_names: List[str], base_dir: Path):
        """Process multiple files in a batch with parallel OpenAI calls for deployment and architecture analysis."""
        from concurrent.futures import ThreadPoolExecutor, as_completed
        if not file_paths:
            return
            
        print(f"Processing {len(file_paths)} files with parallel LLM analysis")
        
        batch_data = []
        with ThreadPoolExecutor(max_workers=20) as executor:
            future_to_file = {}
            
            for file_path, language, module_name in zip(file_paths, languages, module_names):
                try:
                    with open(file_path, 'r', encoding='utf-8') as f:
                        content = f.read()
                    
                    parent_dir = self.create_directory_structure(repo_name, Path(file_path), base_dir)
                    file_name = Path(file_path).name
                    
                    deployment_future = executor.submit(analyze_file_for_deployment, Path(file_path), content)
                    architecture_future = executor.submit(analyze_deployment_architecture, Path(file_path), content)
                    
                    future_to_file[deployment_future] = {
                        'type': 'deployment',
                        'file_path': file_path,
                        'content': content,
                        'parent_dir': parent_dir,
                        'file_name': file_name,
                        'language': language,
                        'module_name': module_name
                    }
                    
                    future_to_file[architecture_future] = {
                        'type': 'architecture',
                        'file_path': file_path,
                        'content': content,
                        'parent_dir': parent_dir,
                        'file_name': file_name,
                        'language': language,
                        'module_name': module_name
                    }
                    
                except Exception as e:
                    print(f"Error reading file {file_path}: {e}")
                    continue
            
            file_results = {}
            for future in as_completed(future_to_file):
                file_info = future_to_file[future]
                file_path = file_info['file_path']
                
                try:
                    analysis = future.result()
                    if file_path not in file_results:
                        file_results[file_path] = file_info.copy()
                    
                    if file_info['type'] == 'deployment':
                        file_results[file_path]['deployment_analysis'] = analysis
                    elif file_info['type'] == 'architecture':
                        file_results[file_path]['architecture_analysis'] = analysis
                except Exception as e:
                    print(f"Error analyzing file {file_path} ({file_info['type']}): {e}")
            
            for file_path, data in file_results.items():
                if 'deployment_analysis' in data and 'architecture_analysis' in data:
                    batch_data.append(data)
        
        if batch_data:
            self._process_batch(batch_data, repo_name)
            print(f"Completed processing {len(batch_data)} files")
        
    def _process_batch(self, batch_data: List[dict], repo_name: str):
        with self.driver.session() as session:
            for data in batch_data:
                try:
                    session.write_transaction(
                        self._create_file_node_tx,
                        repo_name,
                        data['file_path'],
                        data['content'],
                        data['deployment_analysis'],
                        data['architecture_analysis'],
                        data['parent_dir'],
                        data['file_name'],
                        data['language'],
                        data['module_name']
                    )
                except Exception as e:
                    print(f"Error processing file {data['file_path']}: {e}")
        
    def _create_file_node_tx(self, tx, repo_name: str, file_path: str, content: str, 
                            deployment_analysis: dict, architecture_analysis: dict, 
                            parent_dir: str, file_name: str, language: str, module_name: str):
        if parent_dir == repo_name:
            tx.run(
                """
                MERGE (f:File {path: $path})
                SET f.language = $language, 
                    f.module = $module_name,
                    f.name = $file_name,
                    f.content = $content,
                    f.summary = $summary,
                    
                    f.has_long_tasks = $has_long_tasks,
                    f.longest_task_duration_minutes = $longest_task_duration_minutes,
                    f.average_execution_time_minutes = $average_execution_time_minutes,
                    f.task_breakdown = $task_breakdown,
                    
                    f.external_packages = $external_packages,
                    f.internal_imports = $internal_imports,
                    f.external_services = $external_services,
                    f.requires_filesystem = $requires_filesystem,
                    f.requires_state_management = $requires_state_management,
                    
                    f.suitable_for_lambda = $suitable_for_lambda,
                    f.lambda_blockers = $lambda_blockers,
                    f.required_lambda_layers = $required_lambda_layers,
                    f.lambda_limitations = $lambda_limitations,
                    
                    f.suitable_for_microservice = $suitable_for_microservice,
                    f.container_dependencies = $container_dependencies,
                    f.requires_persistent_storage = $requires_persistent_storage,
                    f.microservice_external_communications = $microservice_external_communications,
                    
                    f.deployment_type = $deployment_type,
                    f.migration_complexity = $migration_complexity,
                    f.estimated_hours = $estimated_hours,
                    f.migration_steps = $migration_steps,
                    f.recommendation_reason = $recommendation_reason
                    
                WITH f
                MATCH (r:Repository {name: $repo_name})
                MERGE (r)-[:CONTAINS]->(f)
                """,
                {
                    "path": file_path,
                    "language": language,
                    "module_name": module_name,
                    "file_name": file_name,
                    "repo_name": repo_name,
                    "content": content,
                    "summary": deployment_analysis.get('summary', ''),
                    "has_long_tasks": architecture_analysis.get('execution_analysis', {}).get('has_long_tasks', False),
                    "longest_task_duration_minutes": architecture_analysis.get('execution_analysis', {}).get('longest_task_duration_minutes', 0),
                    "average_execution_time_minutes": architecture_analysis.get('execution_analysis', {}).get('average_execution_time_minutes', 0),
                    "task_breakdown": json.dumps(architecture_analysis.get('execution_analysis', {}).get('task_breakdown', [])),
                    "external_packages": json.dumps(architecture_analysis.get('dependencies', {}).get('external_packages', [])),
                    "internal_imports": json.dumps(architecture_analysis.get('dependencies', {}).get('internal_imports', [])),
                    "external_services": json.dumps(architecture_analysis.get('dependencies', {}).get('external_services', [])),
                    "requires_filesystem": architecture_analysis.get('dependencies', {}).get('requires_filesystem', False),
                    "requires_state_management": architecture_analysis.get('dependencies', {}).get('requires_state_management', False),
                    "suitable_for_lambda": architecture_analysis.get('lambda_assessment', {}).get('suitable_for_lambda', False),
                    "lambda_blockers": json.dumps(architecture_analysis.get('lambda_assessment', {}).get('lambda_blockers', [])),
                    "required_lambda_layers": json.dumps(architecture_analysis.get('lambda_assessment', {}).get('required_lambda_layers', [])),
                    "lambda_limitations": json.dumps(architecture_analysis.get('lambda_assessment', {}).get('lambda_limitations', [])),
                    "suitable_for_microservice": architecture_analysis.get('microservice_assessment', {}).get('suitable_for_microservice', False),
                    "container_dependencies": json.dumps(architecture_analysis.get('microservice_assessment', {}).get('container_dependencies', [])),
                    "requires_persistent_storage": architecture_analysis.get('microservice_assessment', {}).get('requires_persistent_storage', False),
                    "microservice_external_communications": json.dumps(architecture_analysis.get('microservice_assessment', {}).get('external_communications', [])),
                    "deployment_type": architecture_analysis.get('recommendation', {}).get('deployment_type', 'unknown'),
                    "migration_complexity": architecture_analysis.get('recommendation', {}).get('migration_complexity', 'unknown'),
                    "estimated_hours": architecture_analysis.get('recommendation', {}).get('estimated_hours', 0),
                    "migration_steps": json.dumps(architecture_analysis.get('recommendation', {}).get('migration_steps', [])),
                    "recommendation_reason": architecture_analysis.get('recommendation', {}).get('reason', '')
                }
            )
        else:
            tx.run(
                """
                MERGE (f:File {path: $path})
                SET f.language = $language, 
                    f.module = $module_name,
                    f.name = $file_name,
                    f.content = $content,
                    f.summary = $summary,
                    
                    f.has_long_tasks = $has_long_tasks,
                    f.longest_task_duration_minutes = $longest_task_duration_minutes,
                    f.average_execution_time_minutes = $average_execution_time_minutes,
                    f.task_breakdown = $task_breakdown,
                    
                    f.external_packages = $external_packages,
                    f.internal_imports = $internal_imports,
                    f.external_services = $external_services,
                    f.requires_filesystem = $requires_filesystem,
                    f.requires_state_management = $requires_state_management,
                    
                    f.suitable_for_lambda = $suitable_for_lambda,
                    f.lambda_blockers = $lambda_blockers,
                    f.required_lambda_layers = $required_lambda_layers,
                    f.lambda_limitations = $lambda_limitations,
                    
                    f.suitable_for_microservice = $suitable_for_microservice,
                    f.container_dependencies = $container_dependencies,
                    f.requires_persistent_storage = $requires_persistent_storage,
                    f.microservice_external_communications = $microservice_external_communications,
                    
                    f.deployment_type = $deployment_type,
                    f.migration_complexity = $migration_complexity,
                    f.estimated_hours = $estimated_hours,
                    f.migration_steps = $migration_steps,
                    f.recommendation_reason = $recommendation_reason
                    
                WITH f
                MATCH (d:Directory {path: $parent_dir})
                MERGE (d)-[:CONTAINS]->(f)
                """,
                {
                    "path": file_path,
                    "language": language,
                    "module_name": module_name,
                    "file_name": file_name,
                    "parent_dir": parent_dir,
                    "content": content,
                    "summary": deployment_analysis.get('summary', ''),
                    "has_long_tasks": architecture_analysis.get('execution_analysis', {}).get('has_long_tasks', False),
                    "longest_task_duration_minutes": architecture_analysis.get('execution_analysis', {}).get('longest_task_duration_minutes', 0),
                    "average_execution_time_minutes": architecture_analysis.get('execution_analysis', {}).get('average_execution_time_minutes', 0),
                    "task_breakdown": json.dumps(architecture_analysis.get('execution_analysis', {}).get('task_breakdown', [])),
                    "external_packages": json.dumps(architecture_analysis.get('dependencies', {}).get('external_packages', [])),
                    "internal_imports": json.dumps(architecture_analysis.get('dependencies', {}).get('internal_imports', [])),
                    "external_services": json.dumps(architecture_analysis.get('dependencies', {}).get('external_services', [])),
                    "requires_filesystem": architecture_analysis.get('dependencies', {}).get('requires_filesystem', False),
                    "requires_state_management": architecture_analysis.get('dependencies', {}).get('requires_state_management', False),
                    "suitable_for_lambda": architecture_analysis.get('lambda_assessment', {}).get('suitable_for_lambda', False),
                    "lambda_blockers": json.dumps(architecture_analysis.get('lambda_assessment', {}).get('blockers', [])),
                    "required_lambda_layers": json.dumps(architecture_analysis.get('lambda_assessment', {}).get('required_lambda_layers', [])),
                    "lambda_limitations": json.dumps(architecture_analysis.get('lambda_assessment', {}).get('lambda_limitations', [])),
                    "suitable_for_microservice": architecture_analysis.get('microservice_assessment', {}).get('suitable_for_microservice', False),
                    "container_dependencies": json.dumps(architecture_analysis.get('microservice_assessment', {}).get('container_dependencies', [])),
                    "requires_persistent_storage": architecture_analysis.get('microservice_assessment', {}).get('requires_persistent_storage', False),
                    "microservice_external_communications": json.dumps(architecture_analysis.get('microservice_assessment', {}).get('external_communications', [])),
                    "deployment_type": architecture_analysis.get('recommendation', {}).get('deployment_type', 'Keep_Monolith'),
                    "migration_complexity": architecture_analysis.get('recommendation', {}).get('migration_complexity', 'Unknown'),
                    "estimated_hours": architecture_analysis.get('recommendation', {}).get('estimated_hours', 0),
                    "migration_steps": json.dumps(architecture_analysis.get('recommendation', {}).get('migration_steps', [])),
                    "recommendation_reason": architecture_analysis.get('recommendation', {}).get('reason', '')
                }
            )

    def create_entities_batch(self, rows: List[Dict[str, Any]]):
        """Batch create entities using UNWIND."""
        if not rows:
            return
        query = """
        UNWIND $rows AS row
        MERGE (e:CodeEntity {qualified_name: row.qualified_name})
        SET e.name = row.name,
            e.entity_type = row.entity_type,
            e.language = row.language,
            e.visibility = row.visibility,
            e.file_path = row.file_path,
            e.start_line = row.start_line,
            e.end_line = row.end_line,
            e.metadata = row.metadata,
            e.repo = row.repo_name
        WITH e, row
        MATCH (f:File {path: row.file_path})
        MERGE (f)-[:DECLARES]->(e)
        """
        self.run_query(query, {"rows": rows})
    
    def create_relationships_batch(self, rows: List[Dict[str, Any]]):
        """Batch create relationships."""
        if not rows:
            return
        imports = [r for r in rows if r.get('rel_type') == 'imports']
        others = [r for r in rows if r.get('rel_type') != 'imports']

        if imports:
            q_imports = """
            UNWIND $rows AS row
            MERGE (f:File {path: row.source})
            MERGE (i:Import {path: row.target})
            MERGE (f)-[r:IMPORTS]->(i)
            SET r.metadata = row.metadata
            """
            self.run_query(q_imports, {"rows": imports})

        if others:
            q_rels = """
            UNWIND $rows AS row
            MATCH (source:CodeEntity {qualified_name: row.source})
            MATCH (target:CodeEntity {qualified_name: row.target})
            MERGE (source)-[r:RELATES {type: row.rel_type}]->(target)
            SET r.metadata = row.metadata
            """
            self.run_query(q_rels, {"rows": others})
            
    def get_statistics(self):
        with self.driver.session() as session:
            result = session.run("""
                MATCH (e:CodeEntity)
                RETURN e.language as language, e.entity_type as type, count(*) as count
                ORDER BY language, type
            """)
            return [record.data() for record in result]
            
    def close(self):
        self.db_client.close()


@observe(name="process_repositories", type="agent")
def process_repositories(base_dir_path: str):
    """Scan and process repositories under base_dir_path to build the Neo4j Knowledge Graph."""
    base_dir = Path(base_dir_path)
    extractor = UniversalExtractor()
    builder = UniversalGraphBuilder()
    
    try:
        source_files = LanguageDetector.collect_source_files(base_dir)
        print(f"Found {len(source_files)} source files to scan.")
        
        repos = {}
        for repo_name, file_path, language, module_name in source_files:
            if repo_name not in repos:
                repos[repo_name] = []
            repos[repo_name].append((file_path, language, module_name))
            
        for repo_name, files in repos.items():
            print(f"\n📁 Processing repository: {repo_name}")
            builder.create_repository_node(repo_name)
            
            entity_count = 0
            relationship_count = 0
            entity_buffer: List[Dict[str, Any]] = []
            rel_buffer: List[Dict[str, Any]] = []
            
            def flush_buffers():
                nonlocal entity_buffer, rel_buffer
                if entity_buffer:
                    builder.create_entities_batch(entity_buffer)
                    entity_buffer = []
                if rel_buffer:
                    builder.create_relationships_batch(rel_buffer)
                    rel_buffer = []
            
            file_batch_size = 50
            for i in range(0, len(files), file_batch_size):
                batch_files = files[i:i+file_batch_size]
                
                batch_paths = [str(f[0]) for f in batch_files]
                batch_languages = [f[1] for f in batch_files]
                batch_modules = [f[2] for f in batch_files]
                
                builder.create_file_node_batch(repo_name, batch_paths, batch_languages, batch_modules, base_dir)
                
                for file_path, language, module_name in batch_files:
                    print(f"  📄 {language}: {file_path.name}")
                    
                    parse_result = extractor.parse_file(file_path, language)
                    if not parse_result:
                        continue
                    
                    tree, source = parse_result
                    entities, relationships = extractor.extract_entities_and_relationships(
                        tree, source, language, file_path, module_name
                    )
                    
                    for entity in entities:
                        row = {
                            "qualified_name": entity.qualified_name,
                            "name": entity.name,
                            "entity_type": entity.entity_type,
                            "language": entity.language,
                            "visibility": entity.visibility,
                            "file_path": str(file_path),
                            "start_line": entity.start_line,
                            "end_line": entity.end_line,
                            "metadata": json.dumps(entity.metadata),
                            "repo_name": repo_name,
                        }
                        entity_buffer.append(row)
                        entity_count += 1
                        if len(entity_buffer) >= 1000:
                            flush_buffers()
                    
                    for relationship in relationships:
                        try:
                            rel_row = {
                                "source": relationship.source,
                                "target": relationship.target,
                                "rel_type": relationship.relationship_type,
                                "metadata": json.dumps(relationship.metadata),
                            }
                            rel_buffer.append(rel_row)
                            relationship_count += 1
                            if len(rel_buffer) >= 1000:
                                flush_buffers()
                        except Exception as e:
                            print(f"    ⚠️  Failed to buffer relationship: {e}")
            
            flush_buffers()
            print(f"  ✅ {repo_name}: {entity_count} entities, {relationship_count} relationships inserted.")
            
        print("\n📊 Final statistics of code graph:")
        for stat in builder.get_statistics():
            print(f"  {stat['language']} {stat['type']}: {stat['count']}")
            
    finally:
        builder.close()
