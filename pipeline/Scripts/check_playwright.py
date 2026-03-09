#!/usr/bin/env python3
"""Quick check: Is Playwright installed and working in this environment?"""
import sys
print(f"Python version: {sys.version}")
print(f"Python executable: {sys.executable}")
print()

# Check if playwright is installed
try:
    import playwright
    try:
        version = playwright.__version__
    except AttributeError:
        version = "(version not exposed)"
    print(f"✓ Playwright package installed: {version}")
except ImportError:
    print("✗ Playwright package NOT installed")
    print("  Install with: pip install playwright")
    print("  Then run: playwright install chromium")
    sys.exit(1)

# Check if playwright browsers are available
try:
    from playwright.sync_api import sync_playwright
    print("✓ Playwright sync_api available")
    
    # Try to start playwright
    print("\nTrying to launch browser...")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        print("✓ Chromium browser launched successfully!")
        
        page = browser.new_page()
        page.goto("https://example.com")
        title = page.title()
        print(f"✓ Page loaded: {title}")
        
        browser.close()
    print("\n✅ Playwright is WORKING correctly in this environment!")
    
except NotImplementedError as e:
    print(f"\n✗ Python 3.13 Windows limitation detected: {e}")
    print("\n  Playwright doesn't work with Python 3.13 on Windows due to asyncio.subprocess issues.")
    print("  Options:")
    print("    1. Use Python 3.11 or 3.12 instead")
    print("    2. Disable Playwright (works for most sites)")
    print("    3. Run on Linux/WSL")
    
except Exception as e:
    print(f"\n✗ Playwright failed to start: {type(e).__name__}: {e}")
    print("\nIf you see 'Executable doesn't exist', run:")
    print("  playwright install chromium")
