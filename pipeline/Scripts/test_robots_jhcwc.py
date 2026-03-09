"""Debug robots.txt parsing for jhcwc.org."""

from urllib.robotparser import RobotFileParser
from config import USER_AGENT
import httpx

url = "https://www.jhcwc.org/"
robots_url = "https://www.jhcwc.org/robots.txt"

print(f"Testing URL: {url}")
print(f"User-Agent: {USER_AGENT}\n")

# Fetch robots.txt
client = httpx.Client(timeout=10)
response = client.get(robots_url)
print(f"robots.txt status: {response.status_code}")
print(f"robots.txt length: {len(response.text)} chars\n")

# Parse with RobotFileParser
rp = RobotFileParser()
rp.parse(response.text.splitlines())

# Test can_fetch
can_fetch = rp.can_fetch(USER_AGENT, url)
print(f"can_fetch('{USER_AGENT}', '{url}'): {can_fetch}")

# Also test with common user agents
test_agents = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Googlebot/2.1",
    "*",
]

for agent in test_agents:
    result = rp.can_fetch(agent, url)
    print(f"can_fetch('{agent}', '{url}'): {result}")

client.close()
