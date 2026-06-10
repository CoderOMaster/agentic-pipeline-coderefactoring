import os
import functools

# Fail-open tracing utility for TraceRoot

_has_traceroot = False
try:
    import traceroot
    _has_traceroot = True
except ImportError:
    pass

def is_tracing_enabled() -> bool:
    """Check if traceroot is installed and TRACEROOT_API_KEY is configured in the environment."""
    return _has_traceroot and bool(os.getenv("TRACEROOT_API_KEY"))

def observe(func=None, *, name=None, type="span", metadata=None, tags=None):
    """
    Safe decorator that wraps traceroot.observe.
    Fails open if traceroot is not installed or API key is not present.
    Supports both:
      @observe
      def my_func(): ...
    and
      @observe(name="custom_name", type="tool")
      def my_func(): ...
    """
    if func is not None:
        # Called as @observe without arguments
        if is_tracing_enabled():
            try:
                return traceroot.observe(type=type)(func)
            except Exception:
                return func
        return func

    def decorator(f):
        if is_tracing_enabled():
            try:
                span_name = name or f.__name__
                return traceroot.observe(name=span_name, type=type, metadata=metadata, tags=tags)(f)
            except Exception:
                return f
        return f
    return decorator
