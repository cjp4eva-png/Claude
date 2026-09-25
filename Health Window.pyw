"""The health window is the Compass Recorder now (block 23, section 3): this starts the same thing."""
import os, runpy  # noqa: E401
runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "Compass Recorder.pyw"), run_name="__main__")
