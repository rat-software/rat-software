"""
Analysis module for the RAT application.

This file contains the routing and data processing logic required to generate 
and render the analysis dashboard for a specific study. It processes statistics 
from results, evaluations, classifiers, and domains to be passed to the view layer.
"""

from .. import app, db
from ..utils.access import study_access_required
from ..models import Study
from flask import render_template, redirect, url_for
from flask_security import login_required
from ..utils.classifier_dashboard import summarize as summarize_values, summarize_counter
from .analysis_func import (get_result_stats, get_evaluation_stats,
                           get_classifier_stats, get_top_main_domains, 
                           get_answer_stats, convert_answer_stats_to_df,
                           get_overlap_stats, get_query_evaluation_stats, get_classifier_top_domains)

import pandas as pd
import io
import re
from ..models import Study, ClassifierIndicator, ClassifierResult

def slugify(s):
    """
    Converts a string into a URL-friendly slug.

    This function converts the input string to lowercase, removes any non-word
    characters (keeping spaces and hyphens), replaces spaces and underscores 
    with hyphens, and strips leading/trailing hyphens.

    Example: "Machine Learning!" -> "machine-learning"

    Args:
        s (str): The original string to convert.

    Returns:
        str: The sanitized, URL-friendly slug.
    """
    s = s.lower().strip()
    s = re.sub(r'[^\w\s-]', '', s)
    s = re.sub(r'[\s_-]+', '-', s)
    s = re.sub(r'^-+|-+$', '', s)
    return s

app.jinja_env.filters['slugify'] = slugify

def _get_analysis_data(study_id):
    """
    Collects and processes all data required for the analysis dashboard page.

    This helper function aggregates general statistics, evaluation results, 
    classifier performance, and domain overlap metrics for a given study. 
    Classifier values are summarized as their "dashboard" block says (app/utils/classifier_dashboard.py).

    Args:
        study_id (int): The unique identifier of the study.

    Returns:
        dict: A comprehensive dictionary containing all aggregated statistics 
              and study metadata required by the Jinja template.
    """
    # Fetch the study or return a 404 error if it doesn't exist
    study = Study.query.get_or_404(study_id)
    
    # Gather general statistics for the dashboard
    result_stats = get_result_stats(study)
    
    # We always load evaluation stats now, regardless of the study type
    evaluation_stats = get_evaluation_stats(study) 
    
    # Fetch additional data for the charts and tables
    top_domains = get_top_main_domains(study, limit=250)
    
    answer_stats = get_answer_stats(study)
    overlap_list = get_overlap_stats(study)
    
    query_eval_stats = get_query_evaluation_stats(study)
    
    # Standard approach: We load the filtered classifier data for the dashboard 
    raw_classifier_stats = get_classifier_stats(study, use_limit=True)
    processed_classifier_stats = {}

    # What each classifier tab shows (app/utils/classifier_dashboard.py): the kind of value comes from the
    # classifier's "dashboard" block (classifier.json), or is guessed from the values (LLM tasks, own classifiers).
    if raw_classifier_stats:
        for classifier_name, clf_data in raw_classifier_stats.items():
            dashboard = clf_data.get('dashboard') or {}
            result_view = dashboard.get('result')
            indicator_views = dashboard.get('indicators') or []
            indicator_data = clf_data.get('indicators') or {}
            processed_classifier_stats[classifier_name] = {
                'is_json': clf_data.get('is_json', False),
                'source_types': {}
            }

            if clf_data.get('is_json'):
                all_keys = set()
                for st, st_data in clf_data.get('source_types', {}).items():
                    if 'keys' in st_data:
                        all_keys.update(st_data['keys'].keys())
                processed_classifier_stats[classifier_name]['available_keys'] = sorted(list(all_keys))

            for source_type, st_data in clf_data.get('source_types', {}).items():
                processed_st = {}
                if clf_data.get('is_json'):
                    processed_st['json_keys'] = {}
                    if 'keys' in st_data:
                        for k, k_stats in st_data['keys'].items():
                            combined = dict(k_stats)
                            if 'raw_stats' in st_data:
                                for err_k, err_v in st_data['raw_stats'].items():
                                    combined[err_k] = combined.get(err_k, 0) + err_v
                            processed_st['json_keys'][k] = summarize_values(combined)
                else:
                    processed_st['classic'] = summarize_values(st_data.get('raw_stats', {}), result_view)
                processed_st['indicators'] = [
                    summarize_indicator(view, (indicator_data.get(source_type) or {}).get(view['key'], {}))
                    for view in indicator_views]

                processed_classifier_stats[classifier_name]['source_types'][source_type] = processed_st

    error_vals = ['error_api', 'error_timeout', 'error_empty', 'error_invalid_json', 'error_no_config', 'error_no_study']
    
    has_classifier_errors = db.session.query(ClassifierIndicator.id).filter(
        ClassifierIndicator.study_id == study.id,
        ClassifierIndicator.value.in_(error_vals)
    ).first() is not None
    
    if not has_classifier_errors:
        has_classifier_errors = db.session.query(ClassifierResult.id).filter(
            ClassifierResult.study_id == study.id,
            ClassifierResult.value.in_(error_vals + ['error', 'classifier_error', 'source_failed', 'classifier_failed_permanently'])
        ).first() is not None

    return {
        'study': study, 
        'result_stats': result_stats, 
        'evaluation_stats': evaluation_stats,
        'classifier_stats': processed_classifier_stats, 
        'top_domains': top_domains, 
        'classifier_top_domains': get_classifier_top_domains(study, limit=250),
        'overlap_list': overlap_list, 
        'answer_stats': answer_stats,
        'query_eval_stats': query_eval_stats,
        'has_classifier_errors': has_classifier_errors,
        'agreement': _agreement_data(study),
        'waves': _waves_data(study),
    }


def _waves_data(study):
    """Waves of a repeated collection (utils/waves.py): None for a study with one wave."""
    from ..utils.waves import compare_waves, wave_summary
    summary = wave_summary(study)
    if len(summary) < 2:
        return None
    numbers = [w['number'] for w in summary]
    return {'summary': summary, 'comparisons': [compare_waves(study, a, b) for a, b in zip(numbers, numbers[1:])]}


def summarize_indicator(view, values):
    """An indicator with a view of its own (dashboard block "indicators") for one source type."""
    if view['kind'] == 'counter':
        return summarize_counter(values, view)
    summary = summarize_values(values, view)
    summary['label'] = view.get('label') or view['key']
    return summary


def _agreement_data(study):
    """Agreement between participants and of LLM tasks with participants (app/utils/agreement.py)."""
    from ..utils.agreement import llm_agreement, question_agreement
    from ..utils.assignment import progress_rows
    rows = question_agreement(study) if study.questions else []
    target = study.ratings_per_item if (study.ratings_per_item or 0) > 0 else None
    coverage = None
    if target:
        per_item = {}
        excluded = {p.id for p in study.participants if p.excluded}
        for pid, items in progress_rows(study).items():
            if pid in excluded:
                continue
            for key, v in items.items():
                if v['done'] and not v['skipped']:
                    per_item[key] = per_item.get(key, 0) + 1
        from ..utils.assignment import assessable_totals
        total, _ = assessable_totals(study)
        coverage = {'target': target, 'total': total, 'enough': sum(1 for n in per_item.values() if n >= target)}
    return {'questions': rows, 'llm': llm_agreement(study) if study.questions else [], 'coverage': coverage}


@app.route('/<int:id>/analysis')
@login_required
@study_access_required()
def analysis(id):
    """
    Renders the main analysis dashboard for a specific study.

    Args:
        id (int): The unique identifier of the study.

    Returns:
        str: The rendered HTML template for the analysis dashboard.
    """
    analysis_data = _get_analysis_data(id)
    return render_template('analysis/analysis.html', **analysis_data)


@app.route('/<int:id>/export-analysis')
@login_required
@study_access_required()
def export_analysis(id):
    """
    Deprecated route: Safely redirects to the central export handler.

    Args:
        id (int): The unique identifier of the study to be exported.

    Returns:
        Response: A Flask redirect response to the new central export route.
    """
    return redirect(url_for('export', id=id))

@app.route('/<int:id>/retry_classifier_errors', methods=['POST'])
@login_required
@study_access_required()
def retry_classifier_errors(id):
    """
    Clears out all explicit error states for classifiers and LLM tasks.
    This effectively resets the queue, allowing the background worker to pick them up again.
    """
    error_vals = ['error_api', 'error_timeout', 'error_empty', 'error_invalid_json', 'error_no_config', 'error_no_study']
    all_errors = error_vals + ['error', 'classifier_error', 'source_failed', 'classifier_failed_permanently']
    
    db.session.query(ClassifierIndicator).filter(
        ClassifierIndicator.study_id == id,
        ClassifierIndicator.value.in_(all_errors)
    ).delete(synchronize_session=False)
    
    db.session.query(ClassifierResult).filter(
        ClassifierResult.study_id == id,
        ClassifierResult.value.in_(all_errors)
    ).delete(synchronize_session=False)
    
    db.session.commit()
    from flask import flash
    flash('Failed AI & Classifier tasks have been reset and queued for a new background retry.', 'success')
    
    return redirect(url_for('analysis', id=id))