"""
Self-healing system components.

Implements:
- Circuit breaker pattern
- Distributed locking
- Interruptible sleep
- Auto-retry with exponential backoff
- Health checks
"""

import asyncio
import time
from typing import Optional, Callable, Any
from enum import Enum
from datetime import datetime
from functools import wraps

from ..config import config
from ..db import db


class CircuitState(str, Enum):
    """Circuit breaker states."""
    CLOSED = "closed"  # Normal operation
    OPEN = "open"      # Failing, reject requests
    HALF_OPEN = "half_open"  # Testing recovery


class CircuitBreaker:
    """
    Circuit breaker pattern for fault tolerance.
    
    States:
    - CLOSED: Normal operation, requests pass through
    - OPEN: Too many failures, reject all requests
    - HALF_OPEN: Testing if system recovered
    
    Transitions:
    - CLOSED → OPEN: After threshold failures
    - OPEN → HALF_OPEN: After recovery timeout
    - HALF_OPEN → CLOSED: On successful request
    - HALF_OPEN → OPEN: On failed request
    """
    
    def __init__(
        self, 
        failure_threshold: int = 3,
        recovery_timeout: int = 300,
        name: str = "default"
    ):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.name = name
        
        self.state = CircuitState.CLOSED
        self.failure_count = 0
        self.last_failure_time: Optional[float] = None
        self.last_success_time: Optional[float] = None
    
    async def call(self, func: Callable, *args, **kwargs) -> Any:
        """
        Execute function through circuit breaker.
        
        Raises:
        - Exception if circuit is OPEN
        - Original exception if function fails
        """
        # Check state
        if self.state == CircuitState.OPEN:
            # Check if recovery timeout elapsed
            if self.last_failure_time and \
               (time.time() - self.last_failure_time) > self.recovery_timeout:
                print(f"[{self.name}] Circuit transitioning OPEN → HALF_OPEN")
                self.state = CircuitState.HALF_OPEN
            else:
                raise Exception(f"Circuit breaker [{self.name}] is OPEN")
        
        # Execute function
        try:
            if asyncio.iscoroutinefunction(func):
                result = await func(*args, **kwargs)
            else:
                result = func(*args, **kwargs)
            
            # Success
            self._on_success()
            return result
        
        except Exception as e:
            # Failure
            self._on_failure(e)
            raise
    
    def _on_success(self):
        """Handle successful request."""
        self.failure_count = 0
        self.last_success_time = time.time()
        
        if self.state == CircuitState.HALF_OPEN:
            print(f"[{self.name}] Circuit transitioning HALF_OPEN → CLOSED")
            self.state = CircuitState.CLOSED
    
    def _on_failure(self, exception: Exception):
        """Handle failed request."""
        self.failure_count += 1
        self.last_failure_time = time.time()
        
        # Instant open on CAPTCHA
        if "CAPTCHA" in str(exception):
            print(f"[{self.name}] CAPTCHA detected - circuit OPEN immediately")
            self.state = CircuitState.OPEN
            return
        
        # Check threshold
        if self.failure_count >= self.failure_threshold:
            if self.state != CircuitState.OPEN:
                print(f"[{self.name}] Circuit transitioning → OPEN ({self.failure_count} failures)")
                self.state = CircuitState.OPEN
    
    def force_open(self):
        """Force circuit open (e.g., for CAPTCHA)."""
        self.state = CircuitState.OPEN
        self.last_failure_time = time.time()
        print(f"[{self.name}] Circuit forced OPEN")
    
    def reset(self):
        """Reset circuit to closed state."""
        self.state = CircuitState.CLOSED
        self.failure_count = 0
        print(f"[{self.name}] Circuit RESET")


class DistributedLock:
    """
    PostgreSQL-based distributed lock using advisory locks.
    
    Ensures only one instance of the scraper runs at a time.
    """
    
    def __init__(self, lock_id: int, timeout: int = 3600):
        self.lock_id = lock_id
        self.timeout = timeout
        self.acquired = False
    
    def __enter__(self):
        """Acquire lock."""
        self.acquired = db.acquire_lock(self.lock_id)
        if not self.acquired:
            raise Exception(f"Failed to acquire lock {self.lock_id}")
        print(f"[Lock] Acquired lock {self.lock_id}")
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Release lock."""
        if self.acquired:
            db.release_lock(self.lock_id)
            print(f"[Lock] Released lock {self.lock_id}")
            self.acquired = False


async def interruptible_sleep(seconds: int, chunk_size: int = 30):
    """
    Sleep in chunks for interruptibility.
    
    Allows for graceful shutdown during long sleeps.
    """
    remaining = seconds
    while remaining > 0:
        sleep_time = min(chunk_size, remaining)
        await asyncio.sleep(sleep_time)
        remaining -= sleep_time


async def retry_with_backoff(
    func: Callable,
    max_attempts: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
    exponential: bool = True
) -> Any:
    """
    Retry function with exponential backoff.
    
    Args:
        func: Function to retry
        max_attempts: Maximum retry attempts
        base_delay: Initial delay between retries
        max_delay: Maximum delay cap
        exponential: Use exponential backoff (vs linear)
    
    Returns:
        Result of successful function call
    
    Raises:
        Last exception if all attempts fail
    """
    last_exception = None
    
    for attempt in range(max_attempts):
        try:
            result = func() if not asyncio.iscoroutinefunction(func) else await func()
            if asyncio.iscoroutine(result):
                result = await result
            return result
        
        except Exception as e:
            last_exception = e
            
            if attempt < max_attempts - 1:
                # Calculate delay
                if exponential:
                    delay = min(base_delay * (2 ** attempt), max_delay)
                else:
                    delay = min(base_delay * (attempt + 1), max_delay)
                
                print(f"[Retry] Attempt {attempt + 1} failed: {e}. Retrying in {delay}s...")
                await asyncio.sleep(delay)
            else:
                print(f"[Retry] All {max_attempts} attempts failed")
    
    raise last_exception


class HealthCheck:
    """
    System health monitoring.
    
    Tracks:
    - Last successful scrape
    - Error rate
    - Circuit breaker status
    - Database connectivity
    """
    
    def __init__(self):
        self.last_success: Optional[datetime] = None
        self.last_error: Optional[datetime] = None
        self.total_operations = 0
        self.total_errors = 0
        self.circuit_breaker: Optional[CircuitBreaker] = None
    
    def record_success(self):
        """Record successful operation."""
        self.last_success = datetime.utcnow()
        self.total_operations += 1
    
    def record_error(self):
        """Record error."""
        self.last_error = datetime.utcnow()
        self.total_operations += 1
        self.total_errors += 1
    
    def get_error_rate(self) -> float:
        """Calculate error rate (0-1)."""
        if self.total_operations == 0:
            return 0.0
        return self.total_errors / self.total_operations
    
    async def check_database(self) -> bool:
        """Check database connectivity."""
        try:
            await db.connect()
            async with db.pool.acquire() as conn:
                await conn.fetchval("SELECT 1")
            return True
        except Exception as e:
            print(f"[Health] Database check failed: {e}")
            return False
    
    async def get_status(self) -> dict:
        """Get current health status."""
        db_healthy = await self.check_database()
        
        return {
            "healthy": db_healthy and self.get_error_rate() < 0.5,
            "last_success": self.last_success.isoformat() if self.last_success else None,
            "last_error": self.last_error.isoformat() if self.last_error else None,
            "error_rate": self.get_error_rate(),
            "total_operations": self.total_operations,
            "total_errors": self.total_errors,
            "database": db_healthy,
            "circuit_state": self.circuit_breaker.state.value if self.circuit_breaker else "unknown"
        }


def with_circuit_breaker(circuit: CircuitBreaker):
    """
    Decorator to wrap function with circuit breaker.
    
    Usage:
        @with_circuit_breaker(my_circuit)
        async def my_function():
            ...
    """
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            return await circuit.call(func, *args, **kwargs)
        return wrapper
    return decorator


# Global instances
scraper_circuit = CircuitBreaker(
    failure_threshold=config.scraper.failure_threshold,
    recovery_timeout=config.scraper.recovery_timeout,
    name="scraper"
)

health_check = HealthCheck()
health_check.circuit_breaker = scraper_circuit
