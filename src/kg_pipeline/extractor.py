import os
import json
from pathlib import Path
from dataclasses import dataclass
from typing import Dict, List, Tuple, Optional, Any
from openai import OpenAI
from tree_sitter_language_pack import get_parser
from config import settings

SUPPORTED_LANGUAGES = {
    '.py': 'python',
    '.rs': 'rust', 
    '.js': 'javascript',
    '.ts': 'typescript',
    '.go': 'go',
    '.sh': 'bash'
}

@dataclass
class CodeEntity:
    name: str
    entity_type: str  # function, struct, class, trait, interface, variable, type
    qualified_name: str
    language: str
    visibility: str
    file_path: str
    start_line: int
    end_line: int
    metadata: Dict[str, Any]

@dataclass
class CodeRelationship:
    source: str
    target: str
    relationship_type: str  # calls, imports, implements, extends, declares
    metadata: Dict[str, Any]


class LanguageDetector:
    @staticmethod
    def detect_language(file_path: Path) -> Optional[str]:
        """Detect programming language from file extension"""
        suffix = file_path.suffix.lower()
        return SUPPORTED_LANGUAGES.get(suffix)
    
    @staticmethod
    def collect_source_files(base_path: Path) -> List[Tuple[str, Path, str, str]]:
        """
        Collect all supported source files
        Returns: List[Tuple[repo_name, file_path, language, module_name]]
        """
        all_files = []
        if not base_path.exists():
            return []
            
        for repo_dir in base_path.iterdir():
            if not repo_dir.is_dir():
                continue
                
            repo_name = repo_dir.name
            
            for root, _, files in os.walk(repo_dir):
                root_path = Path(root)
                
                for fname in files:
                    fpath = root_path / fname
                    language = LanguageDetector.detect_language(fpath)
                    
                    if language:
                        # Generate module name based on file path
                        try:
                            rel_path = fpath.relative_to(repo_dir).with_suffix('')
                        except ValueError:
                            rel_path = Path(fname).with_suffix('')
                        module_parts = [repo_name] + list(rel_path.parts)
                        
                        # Handle special cases
                        if fname in ['mod.rs', '__init__.py']:
                            module_parts = module_parts[:-1]
                        elif fname == 'main.go' and rel_path.parent.name != '.':
                            module_parts[-1] = rel_path.parent.name
                            
                        module_name = '.'.join(module_parts)
                        all_files.append((repo_name, fpath, language, module_name))
        
        return all_files


class UniversalExtractor:
    def __init__(self):
        self.parsers = {}
        self._setup_parsers()
        
        # Language-specific node type mappings
        self.node_mappings = {
            'python': {
                'function': ['function_definition', 'async_function_definition'],
                'class': ['class_definition'],
                'variable': ['assignment', 'augmented_assignment'],
                'import': ['import_statement', 'import_from_statement'],
                'call': ['call']
            },
            'rust': {
                'function': ['function_item'],
                'struct': ['struct_item'],
                'trait': ['trait_item'],
                'impl': ['impl_item'],
                'module': ['mod_item'],
                'import': ['use_declaration'],
                'call': ['call_expression']
            },
            'javascript': {
                'function': ['function_declaration', 'method_definition', 'arrow_function'],
                'class': ['class_declaration'],
                'variable': ['variable_declaration', 'lexical_declaration'],
                'import': ['import_statement'],
                'call': ['call_expression']
            },
            'typescript': {
                'function': ['function_declaration', 'method_definition', 'arrow_function', 'function_signature'],
                'class': ['class_declaration'],
                'interface': ['interface_declaration'],
                'type': ['type_alias_declaration'],
                'variable': ['variable_declaration', 'lexical_declaration'],
                'import': ['import_statement'],
                'call': ['call_expression']
            },
            'go': {
                'function': ['function_declaration', 'method_declaration'],
                'struct': ['type_declaration'],
                'interface': ['type_declaration'],
                'import': ['import_declaration'],
                'call': ['call_expression']
            },
            'bash': {
                'function': ['function_definition'],
                'variable': ['assignment'],
                'import': ['import_statement'],
                'call': ['call_expression']
            }
        }
    
    def _setup_parsers(self):
        """Initialize parsers for all supported languages"""
        for lang in SUPPORTED_LANGUAGES.values():
            try:
                self.parsers[lang] = get_parser(lang)
                print(f"✓ Loaded {lang} parser")
            except Exception as e:
                print(f"✗ Failed to load {lang} parser: {e}")
    
    def parse_file(self, file_path: Path, language: str) -> Optional[Any]:
        """Parse a source file with the appropriate language parser"""
        parser = self.parsers.get(language)
        if not parser:
            return None
            
        try:
            with open(file_path, 'rb') as f:
                source = f.read()

            tree = parser.parse(source)
            return tree, source
        except Exception as e:
            print(f"Error parsing {file_path}: {e}")
            return None
    
    def extract_entities_and_relationships(self, tree, source: bytes, language: str, 
                                         file_path: Path, module_name: str) -> Tuple[List[CodeEntity], List[CodeRelationship]]:
        """Extract entities and relationships from parsed AST"""
        entities = []
        relationships = []
        imports = set()
        
        def get_text(node):
            return source[node.start_byte:node.end_byte].decode('utf-8', errors='ignore')
        
        def get_name_from_node(node):
            """Extract name from various node types"""
            if hasattr(node, 'child_by_field_name'):
                name_node = node.child_by_field_name('name')
                if name_node:
                    return get_text(name_node)
            
            for child in node.named_children:
                if child.type == 'identifier':
                    return get_text(child)
            return 'unknown'
        
        def extract_function(node):
            name = get_name_from_node(node)
            if not name or name == 'unknown':
                return None
                
            visibility = self._get_visibility(node, language, get_text)
            metadata = {}
            
            if language == 'rust':
                metadata.update({
                    'is_async': bool(node.child_by_field_name('async_token')),
                    'is_unsafe': bool(node.child_by_field_name('unsafe_token')),
                    'return_type': self._get_return_type(node, get_text)
                })
            elif language == 'python':
                metadata.update({
                    'is_async': node.type == 'async_function_definition',
                    'decorators': self._get_decorators(node, get_text)
                })
            elif language == 'typescript':
                metadata.update({
                    'return_type': self._get_return_type(node, get_text),
                    'is_async': 'async' in get_text(node).split('(')[0]
                })
            
            return CodeEntity(
                name=name,
                entity_type='function',
                qualified_name=f"{module_name}::{name}",
                language=language,
                visibility=visibility,
                file_path=str(file_path),
                start_line=node.start_point[0] + 1,
                end_line=node.end_point[0] + 1,
                metadata=metadata
            )
        
        def extract_class_or_struct(node):
            name = get_name_from_node(node)
            if not name or name == 'unknown':
                return None
                
            entity_type = 'struct' if language == 'rust' and node.type == 'struct_item' else 'class'
            visibility = self._get_visibility(node, language, get_text)
            
            metadata = {}
            if language == 'rust' and node.type == 'struct_item':
                metadata['fields'] = self._get_struct_fields(node, get_text)
            elif language == 'typescript':
                metadata['is_abstract'] = 'abstract' in get_text(node).split('{')[0]
                
            return CodeEntity(
                name=name,
                entity_type=entity_type,
                qualified_name=f"{module_name}::{name}",
                language=language,
                visibility=visibility,
                file_path=str(file_path),
                start_line=node.start_point[0] + 1,
                end_line=node.end_point[0] + 1,
                metadata=metadata
            )
        
        def extract_interface_or_type(node):
            name = get_name_from_node(node)
            if not name or name == 'unknown':
                return None
            
            entity_type = 'interface' if node.type == 'interface_declaration' else 'type'
            
            return CodeEntity(
                name=name,
                entity_type=entity_type,
                qualified_name=f"{module_name}::{name}",
                language=language,
                visibility='public',
                file_path=str(file_path),
                start_line=node.start_point[0] + 1,
                end_line=node.end_point[0] + 1,
                metadata={}
            )
        
        def extract_import(node):
            import_path = self._get_import_path(node, language, get_text)
            if import_path:
                imports.add(import_path)
                return CodeRelationship(
                    source=str(file_path),
                    target=import_path,
                    relationship_type='imports',
                    metadata={'line': node.start_point[0] + 1}
                )
            return None
        
        def extract_call(node, current_function=None):
            if not current_function:
                return None
                
            called_func = self._get_called_function_name(node, language, get_text)
            if called_func:
                return CodeRelationship(
                    source=current_function,
                    target=called_func,
                    relationship_type='calls',
                    metadata={'line': node.start_point[0] + 1}
                )
            return None
        
        # Traverse AST and extract information
        def traverse(node, current_function=None):
            node_types = self.node_mappings.get(language, {})
            
            if node.type in node_types.get('function', []):
                entity = extract_function(node)
                if entity:
                    entities.append(entity)
                    current_function = entity.qualified_name
            
            elif node.type in node_types.get('class', []) or node.type in node_types.get('struct', []):
                entity = extract_class_or_struct(node)
                if entity:
                    entities.append(entity)
            
            elif language == 'typescript' and node.type in node_types.get('interface', []):
                entity = extract_interface_or_type(node)
                if entity:
                    entities.append(entity)
            
            elif language == 'typescript' and node.type in node_types.get('type', []):
                entity = extract_interface_or_type(node)
                if entity:
                    entities.append(entity)
            
            elif node.type in node_types.get('trait', []):
                name = get_name_from_node(node)
                if name != 'unknown':
                    entities.append(CodeEntity(
                        name=name,
                        entity_type='trait',
                        qualified_name=f"{module_name}::{name}",
                        language=language,
                        visibility=self._get_visibility(node, language, get_text),
                        file_path=str(file_path),
                        start_line=node.start_point[0] + 1,
                        end_line=node.end_point[0] + 1,
                        metadata={}
                    ))
            
            elif node.type in node_types.get('import', []):
                rel = extract_import(node)
                if rel:
                    relationships.append(rel)
            
            elif node.type in node_types.get('call', []):
                rel = extract_call(node, current_function)
                if rel:
                    relationships.append(rel)
            
            for child in node.named_children:
                traverse(child, current_function)
        
        traverse(tree.root_node)
        return entities, relationships
    
    def _get_visibility(self, node, language: str, get_text_func) -> str:
        if language == 'rust':
            prev = node.prev_named_sibling
            if prev and prev.type == 'visibility_modifier':
                return get_text_func(prev)
            return 'private'
        elif language == 'python':
            name = get_text_func(node.child_by_field_name('name') or node)
            if name.startswith('__'):
                return 'private'
            elif name.startswith('_'):
                return 'protected'
            return 'public'
        elif language == 'typescript':
            text = get_text_func(node)
            if 'private' in text.split('(')[0]:
                return 'private'
            elif 'protected' in text.split('(')[0]:
                return 'protected'
            return 'public'
        else:
            text = get_text_func(node)
            if 'public' in text:
                return 'public'
            elif 'private' in text:
                return 'private'
            return 'public'
    
    def _get_return_type(self, node, get_text_func) -> Optional[str]:
        return_type_node = node.child_by_field_name('return_type')
        if return_type_node:
            for child in return_type_node.named_children:
                return get_text_func(child)
        return None
    
    def _get_decorators(self, node, get_text_func) -> List[str]:
        decorators = []
        prev = node.prev_named_sibling
        while prev and prev.type == 'decorator':
            decorators.append(get_text_func(prev))
            prev = prev.prev_named_sibling
        return decorators
    
    def _get_struct_fields(self, node, get_text_func) -> List[Dict[str, str]]:
        fields = []
        field_list = node.child_by_field_name('body')
        if field_list:
            for field in field_list.named_children:
                if field.type == 'field_declaration':
                    name_node = field.child_by_field_name('name')
                    type_node = field.child_by_field_name('type')
                    if name_node and type_node:
                        fields.append({
                            'name': get_text_func(name_node),
                            'type': get_text_func(type_node)
                        })
        return fields
    
    def _get_import_path(self, node, language: str, get_text_func) -> Optional[str]:
        if language == 'python':
            if node.type == 'import_statement':
                name_node = node.child_by_field_name('name')
                if name_node:
                    return get_text_func(name_node)
            elif node.type == 'import_from_statement':
                module_node = node.child_by_field_name('module_name')
                if module_node:
                    return get_text_func(module_node)
        elif language == 'rust':
            arg_node = node.child_by_field_name('argument')
            if arg_node:
                return get_text_func(arg_node).replace(' ', '')
        elif language in ['javascript', 'typescript']:
            source_node = node.child_by_field_name('source')
            if source_node:
                return get_text_func(source_node).strip('"\'')
        elif language == 'go':
            for child in node.named_children:
                if child.type == 'import_spec':
                    path_node = child.child_by_field_name('path')
                    if path_node:
                        return get_text_func(path_node).strip('"')
        return None
    
    def _get_called_function_name(self, node, language: str, get_text_func) -> Optional[str]:
        if language == 'python':
            func_node = node.child_by_field_name('function')
            if func_node:
                return get_text_func(func_node).split('.')[-1]
        elif language == 'rust':
            func_node = node.child_by_field_name('function')
            if func_node:
                return get_text_func(func_node)
        elif language in ['javascript', 'typescript']:
            callee_node = node.child_by_field_name('function')
            if callee_node:
                if callee_node.type == 'member_expression':
                    property_node = callee_node.child_by_field_name('property')
                    if property_node:
                        return get_text_func(property_node)
                else:
                    return get_text_func(callee_node)
        elif language == 'go':
            for child in node.named_children:
                if child.type == 'identifier' or child.type == 'selector_expression':
                    return get_text_func(child)
        elif language == 'bash':
            func_node = node.child_by_field_name('function')
            if func_node:
                return get_text_func(func_node)
        return None


def get_repo_structure_string(base_path: str = "agno") -> str:
    """Read local repo_structure.md file if available, or generate a simple directory tree."""
    structure_file = Path("repo_structure.md")
    if structure_file.exists():
        return structure_file.read_text(encoding="utf-8")
    
    # Simple recursive directory list fallback
    tree = []
    def build_tree(path, prefix=""):
        if not path.exists():
            return
        ignore = {'.git', '.github', '__pycache__', 'venv', '.pytest_cache'}
        items = sorted([p for p in path.iterdir() if p.name not in ignore and not p.name.startswith('.')])
        for i, p in enumerate(items):
            is_last = (i == len(items) - 1)
            char = "└── " if is_last else "├── "
            tree.append(f"{prefix}{char}{p.name}")
            if p.is_dir():
                next_prefix = prefix + ("    " if is_last else "│   ")
                build_tree(p, next_prefix)
    
    build_tree(Path(base_path))
    return "\n".join(tree)


def analyze_file_for_deployment(file_path: Path, content: str) -> dict:
    """Analyze a file to determine if it's needed for deployment and generate a summary."""
    try:
        if not content:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
        
        structure = get_repo_structure_string()

        prompt = f"""Analyze the provided code file and create a detailed summary that will be used to determine whether this code should be deployed as a Lambda function or as part of a microservice.

    Repo Structure:
    {structure}

    File Name: {file_path.name}

    File Content:
    {content}

    Analyze the file according to ALL the following sections and compile them into a single comprehensive summary:

    NOTE: SKIP THE SUMMARY (RETURN EMPTY) FOR UNIT TESTS FILE, INTEGRATION FILES, ETC

    ### 1. FILE OVERVIEW
    - **File Path**: [Full path from project root]
    - **Language/Framework**: [detected language]
    - **Primary Purpose**: [Main functionality in 1-2 sentences]
    - **File Type**: [Controller/Service/Repository/Utility/Configuration/Model/etc.]

    ### 2. FUNCTIONAL CHARACTERISTICS
    - **Core Responsibilities**: [List main functions/methods and their purposes]
    - **Business Logic Complexity**: [Simple/Moderate/Complex]
    - **Execution Pattern**: [Event-driven/Request-response/Batch/Streaming/Background]
    - **Expected Execution Time**: [Estimated runtime]
    - **Execution Frequency**: [High/Medium/Low]

    ### 3. DEPENDENCIES & INTEGRATION
    - **External Dependencies**: [List external libraries]
    - **Internal Dependencies**: [List internal files this depends on]
    - **Database Interactions**: [None/Read-only/Read-write]
    - **External Service Calls**: [List APIs/services called]
    - **State Management**: [Stateless/Stateful]

    ### 4. RESOURCE REQUIREMENTS
    - **Memory Profile**: [Low/Medium/High]
    - **CPU Intensity**: [Low/Medium/High]
    - **I/O Operations**: [File system, network, DB]
    - **Startup Time**: [Fast/Moderate/Slow]
    - **Persistent Connections**: [Yes/No]

    ### 5. SCALABILITY FACTORS
    - **Concurrency Model**: [Thread-safe/Isolated/Singleton]
    - **Idempotency**: [Yes/No with reason]
    - **Coupling Level**: [Tight/Loose]
    - **Data Volume**: [Typical volume]
    - **Batch Processing**: [Yes/No]

    ### 6. OPERATIONAL CONSIDERATIONS
    - **Error Handling**: [Robust/Basic/Minimal]
    - **Retry Logic**: [Present/Absent]
    - **Logging Requirements**: [Minimal/Standard/Extensive]
    - **Monitoring Needs**: [Metrics needed]
    - **Configuration**: [ENV variables, secrets needed]

    ### 7. SECURITY & COMPLIANCE
    - **Authentication/Authorization**: [Required mechanisms]
    - **Sensitive Data Handling**: [PII/PCI/HIPAA present?]
    - **Network Requirements**: [Internet/Internal/VPC]

    ### 8. DEPLOYMENT INDICATORS
    **Lambda Function Indicators** (score 0-10):
    - Short execution time (< 15 minutes): [score]
    - Event-driven or simple request-response: [score]
    - Stateless operations: [score]
    - Predictable resource usage: [score]
    - Infrequent or sporadic execution: [score]
    - Simple dependency tree: [score]
    - No persistent connections needed: [score]

    **Microservice Indicators** (score 0-10):
    - Long-running processes: [score]
    - Complex business logic: [score]
    - Maintains persistent connections: [score]
    - Requires specific runtime environment: [score]
    - Heavy resource requirements: [score]
    - Complex state management: [score]
    - High-frequency continuous operations: [score]

    ### 9. METADATA
    - **Lines of Code**: [number]
    - **Review Priority**: [High/Medium/Low]

    Return the analysis in the following JSON format:
    {{
        "summary": "FILE OVERVIEW: ... FUNCTIONAL CHARACTERISTICS: ... DEPENDENCIES & INTEGRATION: ... RESOURCE REQUIREMENTS: ... SCALABILITY FACTORS: ... OPERATIONAL CONSIDERATIONS: ... SECURITY & COMPLIANCE: ... DEPLOYMENT INDICATORS: ... METADATA: ...",
        "needed_for_deployment": true/false
    }}
    """
                            
        client = OpenAI(api_key=settings.OPENAI_API_KEY)
        response = client.chat.completions.create(
            model=settings.DEFAULT_OPENAI_MODEL,
            messages=[
                {"role": "system", "content": "You analyze code files for deployment requirements."},
                {"role": "user", "content": prompt}
            ],
            response_format={"type": "json_object"}
        )
        
        result = json.loads(response.choices[0].message.content)
        return {
            'summary': result.get('summary', 'No summary available'),
            'needed_for_deployment': bool(result.get('needed_for_deployment', True)),
            'reason': result.get('reason', 'Analyzed by OpenAI')
        }
        
    except Exception as e:
        print(f"Error analyzing file {file_path}: {e}")
        return {
            'summary': 'Error analyzing file',
            'needed_for_deployment': True,
            'reason': f'Error: {str(e)}'
        }


def analyze_deployment_architecture(file_path: Path, content: str) -> dict:
    """Analyze file to determine optimal deployment strategy (Lambda vs Microservice)."""
    try:
        if not content:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
        
        prompt = f"""
        Analyze the provided file to determine the optimal deployment strategy (Lambda vs Microservice).
        
        File: {file_path}
        Content:
        {content}

        Provide your response strictly in the following JSON format:
        {{
            "execution_analysis": {{
                "has_long_tasks": boolean,
                "longest_task_duration_minutes": number,
                "average_execution_time_minutes": number,
                "task_breakdown": ["list of identified tasks"]
            }},
            "dependencies": {{
                "external_packages": ["list"],
                "internal_imports": ["list"],
                "external_services": ["list"],
                "requires_filesystem": boolean,
                "requires_state_management": boolean
            }},
            "lambda_assessment": {{
                "suitable_for_lambda": boolean,
                "blockers": ["list of blockers"],
                "required_lambda_layers": ["list"],
                "lambda_limitations": ["limitations"]
            }},
            "microservice_assessment": {{
                "suitable_for_microservice": boolean,
                "container_dependencies": ["list"],
                "requires_persistent_storage": boolean,
                "external_communications": ["list"]
            }},
            "recommendation": {{
                "deployment_type": "Lambda|Microservice|Hybrid|Keep_Monolith",
                "migration_complexity": "Low|Medium|High",
                "estimated_hours": number,
                "migration_steps": ["steps"],
                "reason": "explanation"
            }}
        }}
        """
        
        client = OpenAI(api_key=settings.OPENAI_API_KEY)
        response = client.chat.completions.create(
            model=settings.DEFAULT_OPENAI_MODEL,
            messages=[
                {"role": "system", "content": "You are a Cloud Architecture expert."},
                {"role": "user", "content": prompt}
            ],
            response_format={"type": "json_object"}
        )
        
        result = json.loads(response.choices[0].message.content)
        return {
            'file_name': file_path.name,
            'execution_analysis': result.get('execution_analysis', {}),
            'dependencies': result.get('dependencies', {}),
            'lambda_assessment': result.get('lambda_assessment', {}),
            'microservice_assessment': result.get('microservice_assessment', {}),
            'recommendation': result.get('recommendation', {})
        }
        
    except Exception as e:
        return {
            'file_name': file_path.name,
            'error': str(e),
            'recommendation': {
                'deployment_type': 'Error',
                'migration_complexity': 'Unknown',
                'estimated_hours': 0,
                'reason': f'Error during architecture analysis: {str(e)}'
            }
        }
