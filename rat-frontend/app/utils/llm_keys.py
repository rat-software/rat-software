"""
API keys of the LLM tasks of a study (study.llm_classifiers_json, encrypted with LLM_SECRET_KEY, utils/security.py).

The task dialog sends "PLACEHOLDER_EXISTING_KEY" for "keep the stored key". Before 2026-12-11 a task that had not
been saved yet got this placeholder when it was edited a second time: the server then encrypted and stored the
placeholder itself as the API key, and the provider answered "invalid or expired" although the researcher had
never changed the key. merge_task_keys() never stores the placeholder; key_state() recognises such tasks.
"""
PLACEHOLDER = 'PLACEHOLDER_EXISTING_KEY'
FERNET_PREFIX = 'gAAAAA'


def merge_task_keys(tasks, old_tasks):
    """
    Stored form of the API keys of ``tasks`` (from the dialog), with the stored keys of ``old_tasks``.
    Returns (missing, encryption_failed): display names of tasks without a key, and whether LLM_SECRET_KEY is
    missing. A new plain key is encrypted; the placeholder or an empty key keeps the stored key, if there is one.
    """
    from .security import encrypt_key
    stored = {t.get('id'): t.get('api_key') for t in old_tasks}
    missing, failed = [], False
    for task in tasks:
        key = (task.get('api_key') or '').strip()
        if not key or key == PLACEHOLDER:
            previous = stored.get(task.get('id'))
            task['api_key'] = previous if previous and key_state(previous)[0] != 'broken' else ''
        elif key.startswith(FERNET_PREFIX):
            task['api_key'] = key
        else:
            task['api_key'] = encrypt_key(key)
            if task['api_key'] is None:
                task['api_key'] = ''
                failed = True
        if not task['api_key'] and not _keyless(task):
            missing.append(task.get('display_name') or task.get('id'))
    return missing, failed


def _keyless(task):
    """Local models (Ollama, MLX) need no key."""
    url = (task.get('base_url') or '').lower()
    return url.startswith(('mlx://', 'local://')) or any(x in url for x in ('localhost', '127.0.0.1', '11434', 'ollama'))


def key_state(stored_key):
    """
    (state, plain key) of a stored API key: 'ok' (with the key), 'missing', 'broken' (the stored placeholder of
    the old bug: enter the key again), 'undecryptable' (LLM_SECRET_KEY differs from the one it was saved with).
    A plain key stored before keys were encrypted is used as it is, like the classifier does.
    """
    from .security import decrypt_key
    key = (stored_key or '').strip()
    if not key:
        return 'missing', None
    if key == PLACEHOLDER:
        return 'broken', None
    if not key.startswith(FERNET_PREFIX):
        return 'ok', key
    plain = decrypt_key(key)
    if plain is None:
        return 'undecryptable', None
    if plain.strip() == PLACEHOLDER:
        return 'broken', None
    return 'ok', plain


STATE_MESSAGES = {
    'missing': 'No API key is stored for this task. Enter the key, save the task and the study settings.',
    'broken': 'The stored API key of this task is not a key (an error of an older RAT version stored a '
              'placeholder). Enter the key again, save the task and the study settings.',
    'undecryptable': 'The stored API key cannot be read: LLM_SECRET_KEY of this server differs from the one it '
                     'was saved with. Enter the key again, save the task and the study settings.',
    'unsaved': 'This task is not saved yet: enter its API key to test it (it is stored when you save the study '
               'settings).',
}
