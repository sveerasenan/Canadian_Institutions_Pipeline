"""Test RobotFileParser.read() directly."""

from urllib.robotparser import RobotFileParser

robots_url = "https://www.jhcwc.org/robots.txt"
print(f"Testing: {robots_url}\n")

rp = RobotFileParser(robots_url)
try:
    print("Calling rp.read()...")
    rp.read()
    print("Success!")
    
    can_fetch = rp.can_fetch("CanadianInstitutionsPipeline/1.0", "https://www.jhcwc.org/")
    print(f"can_fetch: {can_fetch}")
except Exception as e:
    print(f"Failed: {type(e).__name__}: {e}")
    print("\nFalling back to empty rules...")
    rp = RobotFileParser()
    rp.parse([])
    can_fetch = rp.can_fetch("CanadianInstitutionsPipeline/1.0", "https://www.jhcwc.org/")
    print(f"can_fetch (fallback): {can_fetch}")
