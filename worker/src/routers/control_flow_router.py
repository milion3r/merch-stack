"""
Control Flow Router - Intelligent error routing

This module provides intelligent error routing and handling using ControlFlow.
It analyzes errors, classifies them, and routes them to the appropriate service
for resolution (Aider for code fixes, LangGraph for replanning, Continue for reassembly).

Key Features:
- AI-powered error classification
- Intelligent routing decisions
- Retry logic with exponential backoff
- Service health monitoring
- Error recovery workflows
"""
import controlflow as cf
from enum import Enum
from typing import Dict, Any, Optional, List
import logging
import httpx
import asyncio
from datetime import datetime
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class ErrorType(Enum):
    """Types of errors that can occur in workflow generation"""
    CODE_ERROR = "code_error"  # Syntax, imports, type errors
    LOGIC_ERROR = "logic_error"  # Business logic, validation failures
    PLAN_INVALID = "plan_invalid"  # Workflow plan issues
    RUNTIME_ERROR = "runtime_error"  # Execution failures
    NETWORK_ERROR = "network_error"  # API, connection issues
    TIMEOUT_ERROR = "timeout_error"  # Timeout exceeded
    RESOURCE_ERROR = "resource_error"  # Memory, disk, CPU issues
    DEPENDENCY_ERROR = "dependency_error"  # Missing packages, APIs


class RouteDecision(Enum):
    """Routing decisions for error handling"""
    ROUTE_TO_AIDER = "aider"  # Fix code with Aider
    ROUTE_TO_LANGGRAPH = "langgraph"  # Replan with LangGraph
    ROUTE_TO_CONTINUE = "continue"  # Reassemble with Continue
    RETRY = "retry"  # Retry same operation
    RETRY_WITH_BACKOFF = "retry_backoff"  # Retry with exponential backoff
    FAIL = "fail"  # Graceful failure
    ESCALATE = "escalate"  # Escalate to human


class ErrorContext(BaseModel):
    """Context information about an error"""
    error_type: ErrorType
    error_message: str
    stack_trace: Optional[str] = None
    retry_count: int = 0
    max_retries: int = 3
    component: str = ""  # Which component failed (plan, template, workflow)
    timestamp: datetime = Field(default_factory=datetime.now)
    metadata: Dict[str, Any] = Field(default_factory=dict)


@cf.flow
def analyze_error(error: Exception, context: Dict[str, Any]) -> ErrorType:
    """
    Analyze error and classify it using AI
    
    Uses ControlFlow to intelligently classify the error based on:
    - Error message content
    - Exception type
    - Stack trace patterns
    - Context information
    
    Args:
        error: The exception that occurred
        context: Additional context about when/where error occurred
        
    Returns:
        ErrorType classification
        
    Example:
        >>> try:
        ...     exec("invalid syntax!")
        ... except SyntaxError as e:
        ...     error_type = analyze_error(e, {"step": "code_generation"})
        >>> error_type == ErrorType.CODE_ERROR
        True
    """
    error_msg = str(error).lower()
    error_class = type(error).__name__.lower()
    
    # Rule-based classification (fast path)
    if any(kw in error_msg for kw in ["syntax", "indentation", "unexpected indent"]):
        logger.info(f"Classified as CODE_ERROR (syntax): {error_msg[:100]}")
        return ErrorType.CODE_ERROR
    
    if any(kw in error_class for kw in ["nameerror", "importerror", "modulenotfounderror"]):
        logger.info(f"Classified as DEPENDENCY_ERROR: {error_class}")
        return ErrorType.DEPENDENCY_ERROR
    
    if any(kw in error_msg for kw in ["connection", "timeout", "unreachable"]):
        logger.info(f"Classified as NETWORK_ERROR: {error_msg[:100]}")
        return ErrorType.NETWORK_ERROR
    
    if any(kw in error_msg for kw in ["memory", "disk", "cpu"]):
        logger.info(f"Classified as RESOURCE_ERROR: {error_msg[:100]}")
        return ErrorType.RESOURCE_ERROR
    
    if "timeout" in error_msg or "timed out" in error_msg:
        logger.info(f"Classified as TIMEOUT_ERROR: {error_msg[:100]}")
        return ErrorType.TIMEOUT_ERROR
    
    # AI-powered classification for complex cases
    task = cf.Task(
        f"Classify this error:\n\nType: {error_class}\nMessage: {error_msg}\n\nContext: {context}",
        result_type=ErrorType,
        instructions=[
            "Analyze the error message and context",
            "Determine if it's a code, logic, plan, runtime, network, timeout, resource, or dependency error",
            "Consider the error type and message content",
            "Return the most specific error type"
        ]
    )
    
    try:
        classification = task.run()
        logger.info(f"AI classified as {classification}: {error_msg[:100]}")
        return classification
    except Exception as e:
        logger.error(f"AI classification failed: {e}, defaulting to RUNTIME_ERROR")
        return ErrorType.RUNTIME_ERROR


@cf.flow
def route_error(
    error_type: ErrorType,
    retry_count: int = 0,
    max_retries: int = 3,
    component: str = ""
) -> RouteDecision:
    """
    Route error to appropriate handler based on error type and retry count
    
    Routing Logic:
    - CODE_ERROR → Aider (fix code)
    - LOGIC_ERROR → LangGraph (replan)
    - PLAN_INVALID → LangGraph (create new plan)
    - NETWORK_ERROR → Retry with backoff (up to max_retries)
    - TIMEOUT_ERROR → Retry with backoff or escalate
    - RESOURCE_ERROR → Fail (can't fix automatically)
    - DEPENDENCY_ERROR → Aider (add missing imports/packages)
    - RUNTIME_ERROR → Retry or Aider
    
    Args:
        error_type: Classification of the error
        retry_count: Number of retries attempted so far
        max_retries: Maximum number of retries allowed
        component: Which component failed
        
    Returns:
        RouteDecision for handling the error
    """
    logger.info(f"Routing {error_type.value} (retry: {retry_count}/{max_retries}, component: {component})")
    
    # CODE_ERROR: Send to Aider for code fixing
    if error_type == ErrorType.CODE_ERROR:
        logger.info("→ Routing to Aider for code fix")
        return RouteDecision.ROUTE_TO_AIDER
    
    # LOGIC_ERROR or PLAN_INVALID: Send to LangGraph for replanning
    elif error_type in [ErrorType.LOGIC_ERROR, ErrorType.PLAN_INVALID]:
        logger.info("→ Routing to LangGraph for replanning")
        return RouteDecision.ROUTE_TO_LANGGRAPH
    
    # DEPENDENCY_ERROR: Send to Aider to add missing imports/packages
    elif error_type == ErrorType.DEPENDENCY_ERROR:
        if retry_count < max_retries:
            logger.info("→ Routing to Aider to fix dependencies")
            return RouteDecision.ROUTE_TO_AIDER
        else:
            logger.warning("→ Max retries exceeded, failing")
            return RouteDecision.FAIL
    
    # NETWORK_ERROR: Retry with backoff
    elif error_type == ErrorType.NETWORK_ERROR:
        if retry_count < max_retries:
            logger.info(f"→ Retry with backoff (attempt {retry_count + 1}/{max_retries})")
            return RouteDecision.RETRY_WITH_BACKOFF
        else:
            logger.warning("→ Max retries exceeded for network error")
            return RouteDecision.ESCALATE
    
    # TIMEOUT_ERROR: Retry or escalate
    elif error_type == ErrorType.TIMEOUT_ERROR:
        if retry_count < 2:
            logger.info(f"→ Retry with extended timeout (attempt {retry_count + 1})")
            return RouteDecision.RETRY_WITH_BACKOFF
        else:
            logger.warning("→ Timeout persists, escalating")
            return RouteDecision.ESCALATE
    
    # RESOURCE_ERROR: Can't fix automatically
    elif error_type == ErrorType.RESOURCE_ERROR:
        logger.error("→ Resource error - cannot fix automatically")
        return RouteDecision.ESCALATE
    
    # RUNTIME_ERROR: Try Aider or retry
    elif error_type == ErrorType.RUNTIME_ERROR:
        if retry_count < max_retries:
            logger.info("→ Routing to Aider to fix runtime error")
            return RouteDecision.ROUTE_TO_AIDER
        else:
            logger.warning("→ Max retries exceeded for runtime error")
            return RouteDecision.FAIL
    
    # Default: Fail safely
    else:
        logger.error(f"→ Unknown error type {error_type}, failing")
        return RouteDecision.FAIL


async def handle_error(
    error: Exception,
    context: Dict[str, Any],
    aider_url: str = "http://langgraph-aider-agent:8004",
    langgraph_url: str = "http://langgraph-agent:8001",
    continue_url: str = "http://langgraph-continue-agent:8005"
) -> Dict[str, Any]:
    """
    Handle error by routing to appropriate service
    
    This is the main entry point for error handling. It:
    1. Analyzes the error to classify it
    2. Determines the best routing decision
    3. Executes the routing (send to service, retry, etc.)
    4. Returns the result
    
    Args:
        error: The exception that occurred
        context: Context about the error (component, retry_count, etc.)
        aider_url: URL of Aider service
        langgraph_url: URL of LangGraph service
        continue_url: URL of Continue service
        
    Returns:
        Dictionary with action taken and result
        
    Example:
        >>> result = await handle_error(
        ...     SyntaxError("invalid syntax"),
        ...     {"component": "template", "retry_count": 0}
        ... )
        >>> result['action']  # 'route_to_aider' or 'retry' or 'fail'
    """
    try:
        # Step 1: Analyze error
        error_type = analyze_error(error, context)
        
        # Step 2: Route error
        retry_count = context.get('retry_count', 0)
        max_retries = context.get('max_retries', 3)
        component = context.get('component', 'unknown')
        
        decision = route_error(error_type, retry_count, max_retries, component)
        
        logger.info(f"Error handling decision: {decision.value}")
        
        # Step 3: Execute routing decision
        if decision == RouteDecision.ROUTE_TO_AIDER:
            return await send_to_aider(error, context, aider_url)
        
        elif decision == RouteDecision.ROUTE_TO_LANGGRAPH:
            return await send_to_langgraph(error, context, langgraph_url)
        
        elif decision == RouteDecision.ROUTE_TO_CONTINUE:
            return await send_to_continue(error, context, continue_url)
        
        elif decision in [RouteDecision.RETRY, RouteDecision.RETRY_WITH_BACKOFF]:
            # Calculate backoff delay
            delay = 2 ** retry_count if decision == RouteDecision.RETRY_WITH_BACKOFF else 0
            
            context['retry_count'] = retry_count + 1
            
            if delay > 0:
                logger.info(f"Waiting {delay}s before retry...")
                await asyncio.sleep(delay)
            
            return {
                'action': 'retry',
                'decision': decision.value,
                'context': context,
                'delay': delay
            }
        
        elif decision == RouteDecision.ESCALATE:
            return {
                'action': 'escalate',
                'error': str(error),
                'error_type': error_type.value,
                'message': 'Error requires human intervention'
            }
        
        else:  # FAIL
            return {
                'action': 'fail',
                'error': str(error),
                'error_type': error_type.value,
                'context': context
            }
    
    except Exception as e:
        logger.error(f"Error handling failed: {e}", exc_info=True)
        return {
            'action': 'fail',
            'error': f"Error handler exception: {str(e)}",
            'original_error': str(error)
        }


async def send_to_aider(error: Exception, context: Dict[str, Any], aider_url: str) -> Dict[str, Any]:
    """
    Send error to Aider for code fixing
    
    Args:
        error: The exception
        context: Error context including failed code
        aider_url: Aider service URL
        
    Returns:
        Result from Aider
    """
    logger.info(f"Sending to Aider: {aider_url}")
    
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{aider_url}/fix-code",
                json={
                    "code": context.get('failed_code', ''),
                    "error": str(error),
                    "component": context.get('component', ''),
                    "requirements": context.get('requirements', {})
                }
            )
            response.raise_for_status()
            result = response.json()
            
            logger.info("Aider fix completed successfully")
            return {
                'action': 'aider_fix',
                'success': result.get('success', False),
                'fixed_code': result.get('code', ''),
                'changes': result.get('changes', [])
            }
    
    except Exception as e:
        logger.error(f"Failed to send to Aider: {e}")
        return {
            'action': 'aider_fix',
            'success': False,
            'error': str(e)
        }


async def send_to_langgraph(error: Exception, context: Dict[str, Any], langgraph_url: str) -> Dict[str, Any]:
    """
    Send error to LangGraph for replanning
    
    Args:
        error: The exception
        context: Error context including failed plan
        langgraph_url: LangGraph service URL
        
    Returns:
        Result from LangGraph
    """
    logger.info(f"Sending to LangGraph: {langgraph_url}")
    
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{langgraph_url}/api/v1/replan",
                json={
                    "original_plan": context.get('plan', {}),
                    "error": str(error),
                    "error_context": context
                }
            )
            response.raise_for_status()
            result = response.json()
            
            logger.info("LangGraph replanning completed successfully")
            return {
                'action': 'langgraph_replan',
                'success': result.get('success', False),
                'new_plan': result.get('plan', {}),
                'changes': result.get('changes', [])
            }
    
    except Exception as e:
        logger.error(f"Failed to send to LangGraph: {e}")
        return {
            'action': 'langgraph_replan',
            'success': False,
            'error': str(e)
        }


async def send_to_continue(error: Exception, context: Dict[str, Any], continue_url: str) -> Dict[str, Any]:
    """
    Send error to Continue for workflow reassembly
    
    Args:
        error: The exception
        context: Error context including templates
        continue_url: Continue service URL
        
    Returns:
        Result from Continue
    """
    logger.info(f"Sending to Continue: {continue_url}")
    
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{continue_url}/reassemble-workflow",
                json={
                    "templates": context.get('templates', []),
                    "error": str(error),
                    "original_workflow": context.get('workflow_code', '')
                }
            )
            response.raise_for_status()
            result = response.json()
            
            logger.info("Continue reassembly completed successfully")
            return {
                'action': 'continue_reassemble',
                'success': result.get('success', False),
                'workflow_code': result.get('code', ''),
                'changes': result.get('changes', [])
            }
    
    except Exception as e:
        logger.error(f"Failed to send to Continue: {e}")
        return {
            'action': 'continue_reassemble',
            'success': False,
            'error': str(e)
        }
