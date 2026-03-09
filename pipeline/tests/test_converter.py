from models import RawOSMElement
from processing.converter import osm_to_institution


def _raw(tags: dict) -> RawOSMElement:
    return RawOSMElement(osm_type="node", osm_id=1, lat=46.0, lon=-63.0, tags=tags)


def test_maps_osm_contact_email_into_direct_email() -> None:
    inst = osm_to_institution(
        _raw(
            {
                "name": "Green Gables Heritage Place",
                "_category": "Heritage Sites",
                "contact:email": "greengables@pc.gc.ca",
            }
        )
    )
    assert inst.direct_email == "greengables@pc.gc.ca"


def test_normalises_mailto_email() -> None:
    inst = osm_to_institution(
        _raw(
            {
                "name": "Example Museum",
                "_category": "Museums",
                "email": "mailto:info@example.ca?subject=hello",
            }
        )
    )
    assert inst.direct_email == "info@example.ca"


def test_maps_social_facebook_variant() -> None:
    inst = osm_to_institution(
        _raw(
            {
                "name": "Example Museum",
                "_category": "Museums",
                "social:facebook": "www.facebook.com/examplemuseum",
            }
        )
    )
    assert inst.facebook_url == "https://www.facebook.com/examplemuseum"
