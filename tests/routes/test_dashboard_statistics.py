"""
Usage statistics of the dashboard (app/views/dashboard.py) on a real (SQLite) database:
super admins are reported separately, studies of super admins only count as super-admin studies,
unique users are counted once per calendar month, newsletter list and column definitions.
All data lies on fixed days in 2025, apart from the data of other tests.
"""
import secrets
from datetime import date, datetime

import pytest

from app import db
from app.models import AnalyticsEvent, Role, Study, User
from app.views import dashboard as d

DAY = date(2025, 3, 10)
AT = datetime(2025, 3, 10, 12, 0)


@pytest.fixture
def data(app):
    """Regular users r1, r2; super admin by flag (sa_flag) and by role (sa_role); events and studies on DAY."""
    created = {'users': [], 'studies': [], 'events': [], 'roles': []}
    with app.app_context():
        role = Role.query.filter_by(name=d.SUPER_ADMIN_ROLE_NAME).first()
        if role is None:
            role = Role(name=d.SUPER_ADMIN_ROLE_NAME, description='', permissions='')
            db.session.add(role)
            created['roles'].append(role)

        def user(name, **kw):
            u = User(email=f'{name}-{secrets.token_hex(3)}@example.com', active=True,
                     fs_uniquifier=secrets.token_hex(16), **kw)
            db.session.add(u)
            created['users'].append(u)
            return u

        r1 = user('r1', create_datetime=AT, newsletter_opt_in=True)
        r2 = user('r2', create_datetime=datetime(2025, 3, 1), newsletter_opt_in=True)
        r3 = user('r3', create_datetime=None, confirmed_at=datetime(2025, 3, 2), newsletter_opt_in=True)  # old account
        r4 = user('r4', create_datetime=None, newsletter_opt_in=True)                      # not confirmed, no date
        sa_flag = user('saflag', super_admin=True, create_datetime=datetime(2024, 1, 1))
        sa_role = user('sarole', create_datetime=datetime(2024, 1, 1))
        sa_role.roles.append(role)
        db.session.flush()
        r3.create_datetime = r4.create_datetime = None     # accounts from before the date was stored
        db.session.flush()

        def study(name, members):
            s = Study(name=name, created_at=AT)
            s.users.extend(members)
            db.session.add(s)
            created['studies'].append(s)
            return s

        s_reg = study('regular', [r1])
        s_sa = study('super admins only', [sa_flag, sa_role])
        study('mixed team', [r2, sa_flag])
        db.session.flush()

        def event(kind, who=None, at=AT, study_id=None):
            e = AnalyticsEvent(event_type=kind, user_id=who.id if who else None, timestamp=at, study_id=study_id)
            db.session.add(e)
            created['events'].append(e)

        for _ in range(2):
            event('login', r1)                                     # two logins of r1 on DAY
        event('login', r2, at=datetime(2025, 3, 3, 9))             # r2: first login of March earlier
        event('login', r2)
        event('login', r1, at=datetime(2025, 2, 27, 9))            # February does not count for March
        event('login', sa_flag)
        event('login', None)                                       # deleted user: regular usage
        event('study_export', r1)
        event('study_export', sa_role)
        event('participant_joined', study_id=s_reg.id)
        event('participant_joined', study_id=s_sa.id)
        event('participant_joined', study_id=s_sa.id)
        db.session.commit()
        created = {k: [o.id for o in v] for k, v in created.items()}
        ids = {k: v.id for k, v in dict(r1=r1, r2=r2, r3=r3, r4=r4, sa_flag=sa_flag, sa_role=sa_role).items()}
        emails = {k: v.email for k, v in dict(r1=r1, r2=r2, r3=r3, r4=r4).items()}
    yield ids, emails
    with app.app_context():
        for i in created['events']:
            db.session.delete(db.session.get(AnalyticsEvent, i))
        for i in created['studies']:
            st = db.session.get(Study, i)
            st.users.clear()
            db.session.delete(st)
        for i in created['users']:
            usr = db.session.get(User, i)
            usr.roles.clear()
            db.session.delete(usr)
        for i in created['roles']:
            db.session.delete(db.session.get(Role, i))
        db.session.commit()


def test_super_admins_by_flag_and_by_role(app, data):
    ids, _ = data
    with app.app_context():
        found = set(d.get_super_admin_ids())
    assert {ids['sa_flag'], ids['sa_role']} <= found
    assert not {ids['r1'], ids['r2']} & found


def test_daily_row_splits_regular_users_and_super_admins(app, data):
    with app.app_context():
        row = d.get_daily_analytics(DAY)
    assert row['Date'] == '2025-03-10'
    assert row['New Registrations'] == 1                       # r1 only
    assert row['Logins'] == 4                                  # r1 twice, r2, deleted user
    assert row['Logins (Super Admins)'] == 1
    assert row['RAT Studies Created'] == 2                     # regular + mixed team
    assert row['RAT Studies Created (Super Admins)'] == 1      # only super admins
    assert row['Results Exported'] == 1
    assert row['Results Exported (Super Admins)'] == 1
    assert row['Participants Joined'] == 1                     # via the study they joined
    assert row['Participants Joined (Super Admins)'] == 2
    assert row['New Newsletter Opt-Ins'] == 1


def test_unique_users_count_once_per_calendar_month(app, data):
    with app.app_context():
        march_3 = d.get_daily_analytics(date(2025, 3, 3))
        march_10 = d.get_daily_analytics(DAY)
    assert march_3['Unique Users'] == 1                        # r2's first login in March
    assert march_10['Unique Users'] == 1                       # r1 (February does not count); r2 already counted
    assert march_10['Unique Users (Super Admins)'] == 1


def test_monthly_unique_users(app, data):
    with app.app_context():
        rows = d.get_monthly_unique_users(date(2025, 2, 1), date(2025, 3, 31))
    assert rows == [
        {'Month': '2025-02', 'Unique Users': 1, 'Unique Users (Super Admins)': 0},
        {'Month': '2025-03', 'Unique Users': 2, 'Unique Users (Super Admins)': 1},
    ]


def test_monthly_unique_users_across_the_turn_of_the_year(app):
    with app.app_context():
        rows = d.get_monthly_unique_users(date(2024, 11, 15), date(2025, 1, 5), [])
    assert [r['Month'] for r in rows] == ['2024-11', '2024-12', '2025-01']


def test_newsletter_list_newest_first_with_date_fallback(app, data):
    _, emails = data
    with app.app_context():
        rows = [r for r in d.build_newsletter_rows() if r[0] in emails.values()]
    assert rows == [
        [emails['r4'], 'Unknown (email not confirmed)'],
        [emails['r3'], '2025-03-02'],                          # confirmation date as fallback
        [emails['r2'], '2025-03-01'],
        [emails['r1'], '2025-03-10'],
    ]


def test_every_daily_column_has_a_definition(app, data):
    with app.app_context():
        columns = list(d.get_daily_analytics(DAY).keys())
    rows = d.build_definition_rows(columns)
    assert [r[1] for r in rows[:len(columns)]] == columns
    missing = [r[1] for r in rows[:len(columns)] if not r[2]]
    assert missing == []
    # the first 13 columns keep their names and order (Looker Studio reads the sheet directly)
    assert columns[:13] == ['Date', 'New Registrations', 'Logins', 'RAT Studies Created', 'QS Studies Created',
                            'New Human Assessment Studies', 'New Studies w/ Surveys', 'New Studies w/ Classifiers',
                            'Participants Joined', 'Extension Downloads', 'Data Uploads', 'Results Exported',
                            'New Newsletter Opt-Ins']


def test_new_users_get_a_registration_date(app):
    with app.app_context():
        u = User(email=f'new-{secrets.token_hex(3)}@example.com', fs_uniquifier=secrets.token_hex(16))
        db.session.add(u)
        db.session.commit()
        try:
            assert u.create_datetime is not None
        finally:
            db.session.delete(u)
            db.session.commit()
