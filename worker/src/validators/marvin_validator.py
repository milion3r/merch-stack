"""
Marvin AI Validator - AI-powered code and logic validation

This module provides AI-powered validation for:
- Workflow plans (logical consistency, missing steps, potential errors)
- Generated Python code (quality, security, performance, best practices)
- Assembled workflows (data flow, error handling, edge cases)

Uses Marvin AI for intelligent analysis and recommendations.
"""
import marvin
from typing import Dict, Any, List
from pydantic import BaseModel, Field
import logging

logger = logging.getLogger(__name__)


class ValidationResult(BaseModel):
    """Result of AI validation"""
    is_valid: bool = Field(description="Whether the validation passed")
    issues: List[str] = Field(default_factory=list, description="List of identified issues")
    suggestions: List[str] = Field(default_factory=list, description="List of improvement suggestions")
    risk_level: str = Field(default="low", description="Risk level: low, medium, high, critical")
    confidence: float = Field(default=0.8, description="AI confidence in the assessment (0.0-1.0)")


@marvin.fn
def validate_workflow_plan(plan: Dict[str, Any]) -> ValidationResult:
    """
    Validate workflow plan using AI
    
    Checks for:
    - Logical consistency between steps
    - Missing or redundant steps
    - Potential execution errors
    - Data flow issues
    - Security concerns
    - Best practices adherence
    
    Args:
        plan: Workflow plan dictionary containing steps, data flow, and metadata
        
    Returns:
        ValidationResult with detailed analysis
        
    Example:
        >>> plan = {
        ...     "name": "data_pipeline",
        ...     "steps": [
        ...         {"name": "fetch_data", "type": "api_call", "retry": 3},
        ...         {"name": "transform", "type": "function"},
        ...         {"name": "save", "type": "database"}
        ...     ],
        ...     "data_flow": [
        ...         {"from": "fetch_data", "to": "transform"},
        ...         {"from": "transform", "to": "save"}
        ...     ]
        ... }
        >>> result = validate_workflow_plan(plan)
        >>> print(f"Valid: {result.is_valid}, Risk: {result.risk_level}")
    """
    pass  # Marvin AI will implement this


@marvin.fn
def validate_generated_code(code: str, context: Dict[str, Any] = None) -> ValidationResult:
    """
    Validate generated Python code using AI
    
    Checks for:
    - Python syntax errors
    - Code quality and readability
    - Security vulnerabilities (SQL injection, XSS, etc.)
    - Performance issues and bottlenecks
    - Error handling completeness
    - Type hint coverage
    - Documentation quality
    - Best practices adherence (PEP 8, PEP 257)
    - Resource management (file handles, connections)
    - Logging implementation
    
    Args:
        code: Python code string to validate
        context: Optional context about the code's purpose and environment
        
    Returns:
        ValidationResult with code analysis
        
    Example:
        >>> code = '''
        ... def fetch_api(url: str) -> dict:
        ...     import requests
        ...     response = requests.get(url)
        ...     return response.json()
        ... '''
        >>> result = validate_generated_code(code)
        >>> if not result.is_valid:
        ...     print("Issues:", result.issues)
    """
    pass  # Marvin AI will implement this


@marvin.fn
def validate_workflow_assembly(workflow_code: str, plan: Dict[str, Any] = None) -> ValidationResult:
    """
    Validate assembled workflow using AI
    
    Checks for:
    - Data flow correctness between steps
    - Error propagation and handling
    - Edge cases coverage
    - Integration points validation
    - State management
    - Retry logic implementation
    - Timeout handling
    - Resource cleanup
    - Prefect decorators usage (@flow, @task)
    - Workflow metadata completeness
    
    Args:
        workflow_code: Complete assembled workflow Python code
        plan: Optional original plan for comparison
        
    Returns:
        ValidationResult with workflow analysis
        
    Example:
        >>> workflow = '''
        ... from prefect import flow, task
        ... 
        ... @task
        ... def step1(): pass
        ... 
        ... @flow
        ... def my_flow():
        ...     step1()
        ... '''
        >>> result = validate_workflow_assembly(workflow)
    """
    pass  # Marvin AI will implement this


def validate_all(
    plan: Dict[str, Any],
    templates: List[str],
    workflow_code: str
) -> Dict[str, ValidationResult]:
    """
    Validate entire workflow generation pipeline
    
    Runs all validators and returns comprehensive results.
    
    Args:
        plan: Workflow plan
        templates: List of generated template codes
        workflow_code: Final assembled workflow code
        
    Returns:
        Dictionary with validation results for each stage
    """
    results = {}
    
    try:
        # Validate plan
        logger.info("Validating workflow plan...")
        results['plan'] = validate_workflow_plan(plan)
        
        # Validate each template
        logger.info(f"Validating {len(templates)} templates...")
        results['templates'] = []
        for i, template in enumerate(templates):
            logger.info(f"Validating template {i+1}/{len(templates)}")
            validation = validate_generated_code(template)
            results['templates'].append(validation)
        
        # Validate assembled workflow
        logger.info("Validating assembled workflow...")
        results['workflow'] = validate_workflow_assembly(workflow_code, plan)
        
        # Calculate overall status
        all_valid = (
            results['plan'].is_valid and
            all(t.is_valid for t in results['templates']) and
            results['workflow'].is_valid
        )
        
        results['overall'] = ValidationResult(
            is_valid=all_valid,
            issues=_collect_all_issues(results),
            suggestions=_collect_all_suggestions(results),
            risk_level=_calculate_max_risk(results)
        )
        
        logger.info(f"Validation complete. Overall valid: {all_valid}")
        
    except Exception as e:
        logger.error(f"Validation error: {e}", exc_info=True)
        results['error'] = str(e)
    
    return results


def _collect_all_issues(results: Dict) -> List[str]:
    """Collect all issues from validation results"""
    issues = []
    if 'plan' in results:
        issues.extend(results['plan'].issues)
    if 'templates' in results:
        for t in results['templates']:
            issues.extend(t.issues)
    if 'workflow' in results:
        issues.extend(results['workflow'].issues)
    return issues


def _collect_all_suggestions(results: Dict) -> List[str]:
    """Collect all suggestions from validation results"""
    suggestions = []
    if 'plan' in results:
        suggestions.extend(results['plan'].suggestions)
    if 'templates' in results:
        for t in results['templates']:
            suggestions.extend(t.suggestions)
    if 'workflow' in results:
        suggestions.extend(results['workflow'].suggestions)
    return suggestions


def _calculate_max_risk(results: Dict) -> str:
    """Calculate maximum risk level across all validations"""
    risk_levels = {'low': 0, 'medium': 1, 'high': 2, 'critical': 3}
    max_risk = 'low'
    
    if 'plan' in results:
        if risk_levels.get(results['plan'].risk_level, 0) > risk_levels[max_risk]:
            max_risk = results['plan'].risk_level
    
    if 'templates' in results:
        for t in results['templates']:
            if risk_levels.get(t.risk_level, 0) > risk_levels[max_risk]:
                max_risk = t.risk_level
    
    if 'workflow' in results:
        if risk_levels.get(results['workflow'].risk_level, 0) > risk_levels[max_risk]:
            max_risk = results['workflow'].risk_level
    
    return max_risk
