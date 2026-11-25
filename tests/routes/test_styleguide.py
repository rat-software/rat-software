"""
Design step 3: the style guide for super admins (/admin/styleguide) shows the building blocks of the researcher
pages. Colours and sizes are read from the token block of custom.css, so the page is always current.
"""
import pytest

from app import db
from app.models import User


@pytest.fixture
def super_admin(app):
    with app.app_context():
        u = User.query.filter_by(email='admin@example.com').first()
        before = u.super_admin
        u.super_admin = True
        db.session.commit()
    yield
    with app.app_context():
        u = User.query.filter_by(email='admin@example.com').first()
        u.super_admin = before
        db.session.commit()


def test_only_super_admins(auth_client):
    assert auth_client.get('/admin/styleguide').status_code == 403


def test_tokens_are_read_from_custom_css(app):
    from app.views.logs import design_tokens
    with app.app_context():
        groups = dict(design_tokens())
    assert {'brand', 'text', 'surfaces and lines', 'meaning'} <= set(groups)
    names = {name for tokens in groups.values() for name, _, _ in tokens}
    assert {'--rat-primary', '--rat-link', '--rat-text', '--rat-border', '--rat-danger', '--rat-fs-sm'} <= names
    primary = next(t for t in groups['brand'] if t[0] == '--rat-primary')
    assert primary[1].lower() == '#33526d' and 'main buttons' in primary[2]


def test_page_shows_every_building_block(super_admin, auth_client):
    r = auth_client.get('/admin/styleguide')
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert 'style="background: var(--rat-primary);"' in html            # colour samples from the tokens
    for section in ('sg-colours', 'sg-type', 'sg-buttons', 'sg-cards', 'sg-hints', 'sg-forms', 'sg-links'):
        assert f'id="{section}"' in html, section
    for block in ('btn btn-primary', 'btn btn-outline-secondary', 'btn btn-outline-danger', 'btn btn-success',
                  'border-success', 'border-warning', 'border-danger', 'alert alert-info', 'rat-list-row',
                  'rat-subcard-title', 'form-control form-control-sm'):
        assert block in html, block


def test_dashboard_links_to_it(super_admin, auth_client):
    assert '/admin/styleguide' in auth_client.get('/dashboard').get_data(as_text=True)
