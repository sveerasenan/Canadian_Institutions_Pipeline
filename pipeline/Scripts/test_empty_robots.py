"""Test empty RobotFileParser behavior."""

from urllib.robotparser import RobotFileParser

# Test 1: Empty parser
rp_empty = RobotFileParser()
print(f"Empty parser can_fetch: {rp_empty.can_fetch('*', 'https://www.jhcwc.org/')}")

# Test 2: Parser with empty rules (allow all)
rp_allow = RobotFileParser()
rp_allow.parse([])  # Empty rules = allow all
print(f"Parser with empty rules can_fetch: {rp_allow.can_fetch('*', 'https://www.jhcwc.org/')}")
