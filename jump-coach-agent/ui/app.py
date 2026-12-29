"""Local app: Chat (the coach), Plan (the Planner) and Log. Everything stays on this machine except model calls."""
import contextvars
import os
import queue
import sys
import threading
import uuid
from datetime import date
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['ANONYMIZED_TELEMETRY'] = 'False'
os.environ['LANGCHAIN_TRACING_V2'] = 'false'
os.environ['LANGSMITH_TRACING'] = 'false'
os.environ['STREAMLIT_SERVER_ADDRESS'] = '127.0.0.1'
os.environ['STREAMLIT_BROWSER_GATHER_USAGE_STATS'] = 'false'

from src.coach import qa
from src.coach.citations import CITE
from src.llm import model_spec_for, get_llm
from src.planner import run, store
from src.planner.log import load_log
from src.planner.render import (_current_week, outline_rows, render_proposal, render_week, week_header,
                                week_rows)
from src.planner.schema import PLAN_METHOD, WEEKDAYS, Profile
from src.progress import reporting
from src.tools import retrieval_config, retrieval_settings

def working(st, label, work, stream=None):
    """Run work() with its progress shown: steps in a status box, and the coach's words in `stream` as they are written.
    The run has its own thread and reports through a queue: only this one may draw on the page."""
    events, out = queue.Queue(), {}

    def target():
        try:
            with reporting(lambda kind, text: events.put((kind, text))):
                out['result'] = work()
        except Exception as exc:
            out['error'] = exc
        finally:
            events.put(None)
    threading.Thread(target=contextvars.copy_context().run, args=(target,), daemon=True).start()
    with st.status(label) as status:
        said = ''
        while (event := events.get()) is not None:
            kind, text = event
            if kind == 'step':
                status.update(label=text)
                status.write(text)
            elif stream is not None:
                said += text
                stream.markdown(CITE.sub('', said))  # the finished answer shows them as numbered sources
        status.update(label='Failed' if 'error' in out else 'Done', state='error' if 'error' in out else 'complete')
    if 'error' in out:
        raise out['error']
    return out['result']


def failed(st, what, exc):
    st.error(f'{what} failed: {type(exc).__name__}: {str(exc)[:300]}')


def chat_tab(st, developer, model, retrieval):
    chat_id = st.session_state.setdefault('chat_id', uuid.uuid4().hex[:12])
    if 'chat' not in st.session_state:
        st.session_state['chat'] = qa.load_chat(chat_id)
    history = st.session_state['chat']
    question = st.chat_input('Ask a question, tell me what you did, or ask to change your plan')
    for i, (asked, result) in enumerate(history):
        with st.chat_message('user'):
            st.write(asked)
        with st.chat_message('assistant'):
            st.markdown(result['rendered'] if developer else result['compact'])
            plan = result['plan']
            if plan is not None:
                result['plan'] = plan_review(st, plan, f'chat_{i}', developer, retrieval)
            if developer:
                developer_details(st, result)
    if question:
        with st.chat_message('user'):
            st.write(question)
        with st.chat_message('assistant'):
            try:
                result = working(st, 'Thinking…', lambda: qa.answer_question(
                    question, llm=get_llm('coach', model_spec=model), retrieval=retrieval, athlete=True,
                    chat_id=chat_id), stream=st.empty())
            except Exception as exc:
                failed(st, 'Question', exc)
                return
        history.append((question, result))
        st.rerun()


def developer_details(st, result):
    check = result['check']
    (st.success if check['passed'] else st.error)('Citation check: ' + ('PASS' if check['passed'] else 'FAIL') +
                                                 (' — ' + '; '.join(check['reasons']) if check['reasons'] else ''))
    with st.expander('Sources'):
        for cid, source in result['retrieved'].items():
            st.markdown(f"[{source['channel']} – {source['title']} @ {source['timestamp']}]({source['url_t']})")
            st.write(source['text'][:300])
            st.caption(f"Cited: {cid in check['cited']} · Promo flag: {source['promo_candidate']}")
    with st.expander('Search queries'):
        for query in result['queries']: st.write(query)
    seconds = '' if result['latency_s'] is None else f"{result['latency_s']:.1f}s · "
    st.caption(f"{seconds}Tokens: {result['tokens']}")


def plan_review(st, plan, key, developer, retrieval):
    """A plan draft to approve, reject or revise; returns the run as it stands after a decision."""
    if plan.status != 'awaiting_approval':
        (st.success if plan.status == 'saved' else st.warning)(render_proposal(plan, full=developer))
        return plan
    st.text(render_proposal(plan, full=developer))
    a, r = st.columns(2)
    decision, comment = None, None
    if a.button('Approve', key=f'{key}_approve'):
        decision = 'approve'
    if r.button('Reject', key=f'{key}_reject'):
        decision = 'reject'
    revise = st.text_input('Ask for changes', key=f'{key}_revise_text')
    if st.button('Revise', key=f'{key}_revise') and revise:
        decision, comment = 'revise', revise
    if decision:
        def decide():
            with retrieval_settings(retrieval):
                return run.resume(plan.thread_id, decision, comment=comment)
        try:
            return working(st, 'Working…', decide)
        except Exception as exc:
            failed(st, 'That', exc)
    return plan


def profile_form(st):
    p = store.load_profile()
    d = p.model_dump(mode='json') if p else {}
    with st.expander('Profile', expanded=p is None), st.form('profile'):
        lifts = d.get('lifts', {})
        squat = st.number_input('Back squat max (lb)', 0.0, 1000.0, float(lifts.get('back_squat_lb', 0.0)))
        clean = st.number_input('Power clean max (lb)', 0.0, 600.0, float(lifts.get('power_clean_lb', 0.0)))
        standing = st.number_input('Standing vertical (in)', 0.0, 60.0, float(d.get('standing_vertical_in') or 0.0))
        approach = st.number_input('Approach vertical (in)', 0.0, 60.0, float(d.get('approach_vertical_in') or 0.0))
        squat_jump = st.number_input('Squat jump (in)', 0.0, 60.0, float(d.get('squat_jump_in') or 0.0))
        drop_jump = st.number_input('Drop jump (in)', 0.0, 60.0, float(d.get('drop_jump_in') or 0.0))
        drop_box = st.number_input('Drop jump box height (in)', 0.0, 60.0, float(d.get('drop_jump_box_in') or 0.0))
        rsi = st.number_input('RSI (repeat-jump test)', 0.0, 6.0, float(d.get('rsi') or 0.0))
        bodyweight = st.number_input('Bodyweight (lb)', 0.0, 500.0, float(d.get('bodyweight_lb') or 0.0))
        height = st.number_input('Height (in)', 0.0, 100.0, float(d.get('height_in') or 0.0))
        reach = st.number_input('Standing reach (in)', 0.0, 130.0, float(d.get('standing_reach_in') or 0.0))
        knees = ['none', 'ache', 'in_tendon_track']
        pain = d.get('knee_pain') or {}
        knee = st.selectbox('Knee pain', knees, knees.index(pain.get('status', 'none')))
        knee_notes = st.text_input('Knee pain notes', pain.get('notes', ''))
        injuries = st.text_input('Injury notes', d.get('injury_notes', ''))
        styles = [None, 'one_foot', 'two_foot', 'both']
        style = st.selectbox('Takeoff', styles, styles.index(d.get('jump_style')))
        days = st.multiselect('Available days', WEEKDAYS, d.get('available_days', ['mon', 'wed', 'fri']))
        per_week = st.number_input('Training days per week', 1, 7, int(d.get('days_per_week', 3)))
        minutes = st.number_input('Minutes per session', 20, 240, int(d.get('session_minutes', 90)))
        equipment = st.text_input('Equipment (comma separated)', ', '.join(d.get('equipment', ['barbell', 'rack', 'box'])))
        years = st.number_input('Years of serious training', 0.0, 30.0, float(d.get('training_age_years', 1.0)))
        event = d.get('event') or {}
        has_event = st.checkbox('I have an event date', bool(event))
        event_date = st.date_input('Event date', date.fromisoformat(event['date']) if event else date.today())
        goal = st.text_input('Goal', d.get('goal', 'jump higher'))
        if st.form_submit_button('Save profile'):
            store.save_profile(Profile.model_validate({
                **d,  # keep what the form does not show
                'training_age_years': years,
                # keep lifts the form does not show (half squat, ...)
                'lifts': {**lifts, **{k: v for k, v in (('back_squat_lb', squat), ('power_clean_lb', clean)) if v}},
                'standing_vertical_in': standing or None, 'approach_vertical_in': approach or None,
                'standing_reach_in': reach or None, 'height_in': height or None,
                'days_per_week': int(per_week), 'available_days': days, 'session_minutes': int(minutes),
                'equipment': [e.strip() for e in equipment.split(',') if e.strip()],
                'event': {'date': event_date.isoformat(), 'name': event.get('name', 'event')} if has_event else None,
                'goal': goal, 'injury_notes': injuries,
                'knee_pain': {'status': knee, 'notes': knee_notes} if knee != 'none' or knee_notes or pain else None,
                'squat_jump_in': squat_jump or None, 'drop_jump_box_in': drop_box or None,
                'drop_jump_in': drop_jump or None, 'rsi': rsi or None,
                'bodyweight_lb': bodyweight or None, 'jump_style': style,
            }))
            st.success('Profile saved.')


def plan_tab(st, developer, retrieval):
    profile_form(st)
    left, right = st.columns(2)
    action = None
    if left.button('New plan', key='plan_new'):
        action = 'new'
    if right.button('Next weeks', key='plan_next'):
        action = 'next_weeks'
    if action:
        def draft():
            with retrieval_settings(retrieval):
                return run.start(action)
        try:
            st.session_state['plan_pending'] = working(st, 'Planning (this takes minutes)…', draft)
        except Exception as exc:
            failed(st, 'Planning', exc)
    if (pending := st.session_state.get('plan_pending')) is not None:
        after = plan_review(st, pending, 'plan', developer, retrieval)
        if after is not pending:
            st.session_state['plan_pending'] = after
            st.rerun()

    program = store.load_program()
    if program is not None:
        st.subheader('Your plan')
        sources = None
        if developer:
            from src.kb.evidence import chunk_meta
            sources = chunk_meta({c for w in program.weeks for d in w.days for s in d.sessions for c in s.cites},
                                 method=PLAN_METHOD)
        st.dataframe(outline_rows(program), hide_index=True, use_container_width=True)
        if program.tendon_track:
            st.caption(f"Knee: {program.tendon_track.stage_id} (next: {program.tendon_track.gate_to_next})")
        today = date.today()
        current = _current_week(program, today)
        starts = [w.start for w in program.weeks]
        if starts:
            start = st.selectbox('Week', starts, index=starts.index(current.start) if current else 0,
                                 format_func=lambda d: f"Week of {d:%b} {d.day}" + (' (this week)' if current and d == current.start else ''))
            week = next(w for w in program.weeks if w.start == start)
            st.caption(week_header(program, week))
            st.dataframe(week_rows(week), hide_index=True, use_container_width=True,
                         column_config={'Notes': st.column_config.TextColumn(width='large')})
            if developer:
                st.text(render_week(program, today, full=True, sources=sources))
        else:
            st.info('No weeks written yet. Press "Next weeks".')


def log_tab(st):
    rows = load_log()[::-1]  # newest first
    if not rows:
        st.info('No training log entries yet. Tell the coach what you did in Chat.')
        return
    st.dataframe([{'Date': r['date'], 'Entry': r['text'], 'Knee pain': r.get('knee_pain')} for r in rows],
                 hide_index=True, use_container_width=True,
                 column_config={'Entry': st.column_config.TextColumn(width='large')})


def main():
    import streamlit as st
    st.set_page_config(page_title='Jump Coach', page_icon='🏀')
    st.title('Jump Coach')
    defaults = retrieval_config()
    with st.sidebar:
        method = st.selectbox('Retrieval method', ['charsplit_matched', 'timewindow', 'charsplit_350'],
                              index=['charsplit_matched', 'timewindow', 'charsplit_350'].index(defaults['method']))
        mode = st.selectbox('Retrieval mode', ['dense', 'bm25', 'hybrid'], index=['dense','bm25','hybrid'].index(defaults['mode']))
        k = st.number_input('k', 1, 10, min(10, max(1, defaults['k'])))
        model = st.text_input('Coach model', model_spec_for('coach'))
        developer = st.checkbox('Developer view', help='Full source links, checks, queries and tokens')
        if st.button('New chat'):
            st.session_state.pop('chat', None)
            st.session_state.pop('chat_id', None)
        with st.expander('Past chats'):
            for chat in qa.list_chats()[:20]:
                if st.button(chat['title'], key=f"open_{chat['id']}"):
                    st.session_state['chat_id'] = chat['id']
                    st.session_state.pop('chat', None)
    retrieval = dict(method=method, mode=mode, k=int(k))
    chat, plan, log = st.tabs(['Chat', 'Plan', 'Log'])
    with chat:
        chat_tab(st, developer, model, retrieval)
    with plan:
        plan_tab(st, developer, retrieval)
    with log:
        log_tab(st)


if __name__ == '__main__':
    main()
