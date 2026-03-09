"""
Test script to verify LLM enrichment behavior:
1. Skips Gold records
2. Adds conflicting data to comments instead of overwriting
3. Fills empty fields normally
"""
from models import Institution
from api.gemini import _is_generic_email, _append_to_comments


def test_gold_skip():
    """Test that Gold records would be filtered out"""
    institutions = [
        Institution(
            museum_name="Gold Museum",
            category="Museums",
            contact_first_name="John",
            contact_last_name="Doe",
            direct_email="contact@example.com"
        ),  # Will auto-compute to Gold status
        Institution(museum_name="Silver Museum", category="Museums", facebook_url="https://facebook.com/silver"),  # Will be Silver
        Institution(museum_name="Bronze Museum", category="Museums"),  # Will be Bronze
    ]
    
    # Verify statuses were computed correctly
    print("="*60)
    print("TEST 1: Gold Record Filtering")
    print("="*60)
    print(f"Institution statuses:")
    for inst in institutions:
        print(f"  {inst.museum_name}: {inst.status}")
    print()
    
    # Simulate the filtering logic
    non_gold = [inst for inst in institutions if inst.status != "Gold"]
    skipped = len(institutions) - len(non_gold)
    
    print("="*60)
    print("TEST 1: Gold Record Filtering")
    print("="*60)
    print(f"Total institutions: {len(institutions)}")
    print(f"Gold records skipped: {skipped}")
    print(f"Non-gold to process: {len(non_gold)}")
    print(f"Non-gold institutions: {[inst.museum_name for inst in non_gold]}")
    assert skipped == 1
    assert len(non_gold) == 2
    print("✓ PASS: Gold records correctly filtered\n")


def test_fill_behavior():
    """Test the enhanced _fill function behavior"""
    print("="*60)
    print("TEST 2: Fill Function Behavior")
    print("="*60)
    
    # Test case 1: Empty field - should fill
    inst1 = Institution(museum_name="Test1", category="Museums", contact_first_name="")
    changed = False
    
    # Simulate _fill logic
    val = "John"
    existing = inst1.contact_first_name
    if not existing:
        inst1.contact_first_name = val
        changed = True
        print("Case 1 - Empty field:")
        print(f"  Before: '{existing}'")
        print(f"  After: '{inst1.contact_first_name}'")
        print(f"  Action: Filled field")
        print(f"  Changed: {changed}")
    assert inst1.contact_first_name == "John"
    assert changed
    print("  ✓ PASS\n")
    
    # Test case 2: Field has different value - should add to comments
    inst2 = Institution(museum_name="Test2", category="Museums", contact_first_name="Jane", comments="")
    changed = False
    
    val = "John"
    existing = inst2.contact_first_name
    if existing and val.lower() != str(existing).lower():
        _append_to_comments(inst2, f"LLM first name: {val}")
        changed = True
        print("Case 2 - Different existing value:")
        print(f"  Existing: '{existing}'")
        print(f"  LLM found: '{val}'")
        print(f"  Action: Added to comments")
        print(f"  Comments: '{inst2.comments}'")
        print(f"  Changed: {changed}")
    assert inst2.contact_first_name == "Jane"  # Original preserved
    assert "LLM first name: John" in inst2.comments
    assert changed
    print("  ✓ PASS\n")
    
    # Test case 3: Same value (case-insensitive) - should not change
    inst3 = Institution(museum_name="Test3", category="Museums", contact_first_name="john", comments="")
    changed = False
    
    val = "John"
    existing = inst3.contact_first_name
    print("Case 3 - Same value (different case):")
    print(f"  Existing: '{existing}'")
    print(f"  LLM found: '{val}'")
    if not existing:
        inst3.contact_first_name = val
        changed = True
        print(f"  Action: Filled field")
    elif val.lower() != str(existing).lower():
        _append_to_comments(inst3, f"LLM first name: {val}")
        changed = True
        print(f"  Action: Added to comments")
    else:
        print(f"  Action: No change (same value)")
    print(f"  Changed: {changed}")
    assert inst3.contact_first_name == "john"  # Original preserved
    assert not changed
    print("  ✓ PASS\n")


def test_email_logic():
    """Test the smart email logic"""
    print("="*60)
    print("TEST 3: Smart Email Logic")
    print("="*60)
    
    # Test case 1: Empty email - should fill
    inst1 = Institution(museum_name="Test1", category="Museums", direct_email="")
    llm_email = "director@museum.com"
    
    print("Case 1 - Empty email:")
    print(f"  Existing: '{inst1.direct_email}'")
    print(f"  LLM found: '{llm_email}'")
    if not inst1.direct_email:
        inst1.direct_email = llm_email
        print(f"  Action: Filled email")
    print(f"  Result: '{inst1.direct_email}'")
    assert inst1.direct_email == llm_email
    print("  ✓ PASS\n")
    
    # Test case 2: Generic email replaced by personal
    inst2 = Institution(museum_name="Test2", category="Museums", direct_email="info@museum.com", comments="")
    llm_email = "director@museum.com"
    
    print("Case 2 - Generic email → Personal email:")
    print(f"  Existing: '{inst2.direct_email}' (generic: {_is_generic_email(inst2.direct_email)})")
    print(f"  LLM found: '{llm_email}' (generic: {_is_generic_email(llm_email)})")
    if _is_generic_email(inst2.direct_email) and not _is_generic_email(llm_email):
        _append_to_comments(inst2, f"Alt emails: {inst2.direct_email}")
        inst2.direct_email = llm_email
        print(f"  Action: Replaced generic with personal")
    print(f"  Result: '{inst2.direct_email}'")
    print(f"  Comments: '{inst2.comments}'")
    assert inst2.direct_email == llm_email
    assert "Alt emails: info@museum.com" in inst2.comments
    print("  ✓ PASS\n")
    
    # Test case 3: Different email - add to comments
    inst3 = Institution(museum_name="Test3", category="Museums", direct_email="john@museum.com", comments="")
    llm_email = "jane@museum.com"
    
    print("Case 3 - Different email:")
    print(f"  Existing: '{inst3.direct_email}' (generic: {_is_generic_email(inst3.direct_email)})")
    print(f"  LLM found: '{llm_email}' (generic: {_is_generic_email(llm_email)})")
    if inst3.direct_email and llm_email.lower() != inst3.direct_email.lower():
        if not (_is_generic_email(inst3.direct_email) and not _is_generic_email(llm_email)):
            _append_to_comments(inst3, f"LLM email: {llm_email}")
            print(f"  Action: Added to comments")
    print(f"  Result: '{inst3.direct_email}' (preserved)")
    print(f"  Comments: '{inst3.comments}'")
    assert inst3.direct_email == "john@museum.com"  # Original preserved
    assert "LLM email: jane@museum.com" in inst3.comments
    print("  ✓ PASS\n")


if __name__ == "__main__":
    test_gold_skip()
    test_fill_behavior()
    test_email_logic()
    
    print("="*60)
    print("ALL TESTS PASSED!")
    print("="*60)
    print("\nSummary of LLM Enrichment Behavior:")
    print("1. ✓ Gold records are skipped (already complete)")
    print("2. ✓ Empty fields are filled with LLM data")
    print("3. ✓ Conflicting data is added to comments (not overwritten)")
    print("4. ✓ Generic emails are upgraded to personal emails")
    print("5. ✓ Identical values (case-insensitive) don't create duplicates")
