"""The super manual tester: the third check on each batch of 10 fixes.

After the fixers and the verifier sign off a batch, the supervisor writes a batch file. The tester checks that the
running app is the build that was signed off, turns each item into a Hercules case, runs the cases one at a time in one
headless browser with video, and stamps each item green (triple green), grey (not proven either way) or red (broken).

Everything here uses the Python standard library, so it can be tested without Hercules installed; only the run itself
calls the ``hercules`` command.
"""

__all__ = ["__version__"]
__version__ = "0.1.0"
