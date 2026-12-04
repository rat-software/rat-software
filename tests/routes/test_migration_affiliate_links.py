"""Migration 0024: the classifier "Affiliate Links" where it is missing; existing rows stay as they are."""
import os

PATH = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'migrations', 'versions',
                    '0024_affiliate_links_classifier.py')


def test_the_migration_adds_the_classifier_only_where_it_is_missing():
    text = open(PATH, encoding='utf-8').read()
    assert "down_revision = '0023_page_device'" in text
    assert "NAME = 'affiliate_links'" in text
    assert "SELECT id FROM classifier WHERE name = :n" in text and 'if exists is None:' in text
    assert "RESULT_TYPES = ('Organic', 'AI Sources')" in text
    assert "setval(pg_get_serial_sequence('classifier', 'id')" in text      # ids were partly written by hand


def test_the_classifier_script_folder_exists():
    folder = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-backend', 'classifier', 'classifiers', 'affiliate_links')
    assert os.path.exists(os.path.join(folder, 'affiliate_links.py'))
