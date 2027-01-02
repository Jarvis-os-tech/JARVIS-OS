import pytest

from control.nlu import IntentCategory, NLUEngine


def test_phonetic_normalization():
    assert NLUEngine.normalize_text("Gervais, what time is it?") == "Jarvis, what time is it?"
    assert NLUEngine.normalize_text("Hey Gervais") == "Hey Jarvis"
    assert NLUEngine.normalize_text("The reason why it's showingspot") == "The reason why it's hotspot"
    assert NLUEngine.normalize_text("Tell me about padmasana") == "Tell me about Padmasana lotus pose"


def test_hinglish_inquiry_analysis():
    res = NLUEngine.analyze("Hum kya kare ringtone")
    assert res.category == IntentCategory.CONVERSATIONAL
    assert res.is_conversational_inquiry is True
    assert res.entities.get('topic') == 'ringtone'


def test_connection_problem_report_analysis():
    res = NLUEngine.analyze("But it's still showing the PC unavailable connection. The reason why it's showingspot")
    assert res.category == IntentCategory.CONVERSATIONAL
    assert res.is_conversational_inquiry is True
    assert res.entities.get('topic') == 'network_connection'



def test_hinglish_control_commands():
    res_vol = NLUEngine.analyze("Awaaz badhao")
    assert res_vol.category == IntentCategory.SYSTEM_CONTROL
    assert res_vol.suggested_action == "volume_up"

    res_stop = NLUEngine.analyze("Chup raho")
    assert res_stop.category == IntentCategory.STANDBY
    assert res_stop.suggested_action == "enter_standby"


def test_removed_phone_companion_tools_are_not_advertised():
    from control.config import Config
    from control.tools import tools_for

    assert not {'phone_pair', 'phone_control'} & {tool['name'] for tool in tools_for(Config())}
    assert not NLUEngine.validate_tool_intent("phone_pair", {}, "Pair my phone")[0]


@pytest.mark.parametrize('tool,args', [
    ('launch_app', {'app': 'WhatsApp'}),
    ('system_control', {'action': 'volume_set', 'value': 50}),
    ('shutdown_system', {}),
])
def test_phone_requests_never_trigger_pc_actions(tool, args):
    assert not NLUEngine.validate_tool_intent(tool, args, 'On my phone, open WhatsApp and set volume to 50')[0]


def test_validate_tool_intent_blocks_intrusive_tools_for_conversational_questions():
    user_text = "Hum kya kare ringtone"
    allowed_contacts, guidance1 = NLUEngine.validate_tool_intent("phone_list_contacts", {}, user_text)
    assert allowed_contacts is False
    assert "The user is asking a conversational question" in guidance1

    allowed_media, guidance2 = NLUEngine.validate_tool_intent("system_control_extension", {"action": "list", "category": "media"}, user_text)
    assert allowed_media is False
    assert "The user is asking a conversational question" in guidance2


def test_validate_tool_intent_blocks_github_authorize_on_repo_scan():
    user_text = "Jarvis, to scan the agent's repository and provide the clear report on that."
    allowed, guidance = NLUEngine.validate_tool_intent("github_authorize", {}, user_text)
    assert allowed is False
    assert "Do NOT invoke github_authorize" in guidance
    assert "local on this PC" in guidance


def test_validate_tool_intent_allows_explicit_github_login():
    user_text = "Please authorize github so we can sync issues"
    allowed, guidance = NLUEngine.validate_tool_intent("github_authorize", {}, user_text)
    assert allowed is True
    assert guidance == ""


def test_standby_farewells():
    for phrase in ["I have to go.", "Goodbye Jarvis", "Bye bye", "See you later", "Chalta hoon"]:
        res = NLUEngine.analyze(phrase)
        assert res.category == IntentCategory.STANDBY
        allowed, _ = NLUEngine.validate_tool_intent("enter_standby", {}, phrase)
        assert allowed is True


@pytest.mark.parametrize('phrase', ['standby mood', 'stand by mode', 'Jarvis, please enter standby mode.',
                                    'mute', 'Can you go to standby?'])
def test_standby_request_has_one_local_and_model_route(phrase):
    from voice.local_speech import command_for
    assert command_for(phrase, {}) == ('enter_standby', {})
    assert NLUEngine.analyze(phrase).suggested_action == 'enter_standby'
    assert NLUEngine.validate_tool_intent('enter_standby', {}, phrase)[0]
    assert not NLUEngine.validate_tool_intent('system_control', {'action': 'mute_set'}, phrase)[0]


@pytest.mark.parametrize('phrase', ['', "Don't enter standby mode", 'What is standby mode?',
                                    'Type "standby mood"', 'mute the speakers'])
def test_standby_mentions_cannot_change_listening_state(phrase):
    from voice.local_speech import command_for
    assert command_for(phrase, {}) != ('enter_standby', {})
    assert not NLUEngine.validate_tool_intent('enter_standby', {}, phrase)[0]


@pytest.mark.parametrize('phrase', [
    "Don't speak until I call you", 'Do not talk until I wake you',
    'Don’t respond again until I say Hey Jarvis',
])
def test_natural_request_to_wait_until_recalled_is_allowed(phrase):
    assert NLUEngine.analyze(phrase).category == IntentCategory.STANDBY
    assert NLUEngine.validate_tool_intent('enter_standby', {}, phrase)[0]


@pytest.mark.parametrize('phrase', [
    'Stop talking', "That's enough", 'Wait, I meant the other window',
    "Don't speak until I finish this sentence",
])
def test_stopping_current_answer_does_not_authorize_standby(phrase):
    assert not NLUEngine.validate_tool_intent('enter_standby', {}, phrase)[0]


@pytest.mark.parametrize('text', [
    'Could you increase the volume?', 'Jarvis, please open the browser.',
    'Can you set brightness to forty percent?', 'First send hi message to me.',
    'Please play the next song.',
])
def test_polite_action_requests_are_not_classified_as_advice(text):
    result = NLUEngine.analyze(text)
    assert not result.is_conversational_inquiry
    allowed, _ = NLUEngine.validate_tool_intent(
        'system_control_extension', {'action': 'next', 'category': 'media'}, text)
    assert allowed


@pytest.mark.parametrize('text', [
    '', 'Open WhatsApp', 'Increase volume', 'What is my PC connection status?',
    'Open the browser, not on my phone', 'Do not use my phone; open the browser on my PC',
    'Type "open it on my phone" in the editor',
])
def test_phone_control_requires_explicit_current_phone_target(text):
    allowed, guidance = NLUEngine.validate_tool_intent('phone_control', {'action': 'status'}, text)
    assert not allowed
    if text.startswith('Type '):
        assert 'Only type' in guidance
    else:
        assert 'PC' in guidance


@pytest.mark.parametrize('text', [
    'Open WhatsApp on my phone', 'On my mobile, open the browser',
    'Check my Android phone connection', 'Increase volume on my phone',
])
def test_explicit_phone_target_allows_phone_tools(text):
    assert NLUEngine.validate_tool_intent('phone_control', {'action': 'status'}, text)[0]


def test_phone_domain_wrapper_cannot_bypass_device_routing():
    args = {'domain': 'phone', 'tool_name': 'phone_pair', 'arguments_json': '{}'}
    assert not NLUEngine.validate_tool_intent('execute_domain_tool', args, 'Open the browser')[0]


def test_explicit_phone_app_request_cannot_use_pc_launcher():
    assert not NLUEngine.validate_tool_intent('launch_app', {'app': 'WhatsApp'},
                                            'Open WhatsApp on my phone')[0]


def test_troubleshooting_with_embedded_action_stays_conversational():
    result = NLUEngine.analyze('Why does increasing the volume not work?')
    assert result.is_conversational_inquiry


@pytest.mark.parametrize('text,expected_action', [
    ('actavtethe testing mood', 'switch_to_test_mode'),
    ('activate the testing mood', 'switch_to_test_mode'),
    ('activate testing mode', 'switch_to_test_mode'),
    ('switch to dev mode', 'switch_to_test_mode'),
    ('activate production mode', 'switch_to_production_mode'),
    ('switch to production mode', 'switch_to_production_mode'),
    ('what mode are you in', 'get_jarvis_mode'),
    ('jarvis mode status', 'get_jarvis_mode'),
    ('check mode', 'get_jarvis_mode'),
])
def test_jarvis_mode_voice_phrases(text, expected_action):
    result = NLUEngine.analyze(text)
    assert result.category == IntentCategory.SYSTEM_CONTROL
    assert result.suggested_action == expected_action


def test_validate_tool_intent_redirects_website_for_platform_connect():
    user_text = "Jarvis, connect to LinkedIn"
    allowed, guidance = NLUEngine.validate_tool_intent("open_website", {"url": "https://linkedin.com"}, user_text)
    assert allowed is False
    assert "connect_platform" in guidance
    assert "linkedin" in guidance


    user_text = "Open specific platform authorization page"
    allowed, guidance = NLUEngine.validate_tool_intent("open_website", {"url": "https://example.com"}, user_text)
    assert "open_platform_authorization" in guidance or "connect_platform" in guidance


def test_device_targets_ignores_paths_and_quoted_literals():
    assert 'phone' not in NLUEngine.device_targets('Type "/tmp/phone/notes.txt"')
    assert 'phone' not in NLUEngine.device_targets('Visit https://phone.example.com')
    assert 'phone' not in NLUEngine.device_targets("Type 'hello phone'")
    # Explicit phone target
    assert 'phone' in NLUEngine.device_targets('On my phone, open the browser')
    # Negated phone is removed
    assert 'phone' not in NLUEngine.device_targets("Don't use my phone; open on PC")


def test_type_text_literal_requires_explicit_request():
    # Matching literal text passes
    assert NLUEngine.validate_tool_intent('type_text', {'text': 'hello world'}, 'Please type "hello world"')[0]
    assert NLUEngine.validate_tool_intent('type_text', {'text': 'hello'}, 'Type hello world now')[0]
    assert not NLUEngine.validate_tool_intent('type_text', {'text': 'hello'}, "Don't type 'hello'")[0]
    assert not NLUEngine.validate_tool_intent('type_text', {'text': 'hello'}, 'Do not type hello')[0]
    assert not NLUEngine.validate_tool_intent(
        'type_text', {'text': 'hello'}, 'I do not want you to type hello')[0]
    assert not NLUEngine.validate_tool_intent(
        'type_text', {'text': 'hello'}, 'I really do not want to type hello')[0]
    assert not NLUEngine.validate_tool_intent(
        'type_text', {'text': 'hello'}, "I didn't want you to type hello")[0]
    assert NLUEngine.validate_tool_intent(
        'type_text', {'text': 'hello'}, "Don't type 'no'; type hello")[0]
    assert not NLUEngine.validate_tool_intent(
        'type_text', {'text': 'no'}, "Don't type 'no'; type hello")[0]
    assert NLUEngine.validate_tool_intent('type_text', {'text': 'enter'}, 'Type enter')[0]
    assert NLUEngine.validate_tool_intent('type_text', {'text': 'file.txt'}, 'Type file.txt')[0]
    assert NLUEngine.validate_tool_intent(
        'type_text', {'text': 'hello, world'}, 'Type hello, world')[0]
    assert not NLUEngine.validate_tool_intent(
        'type_text', {'text': 'hello'}, "Type hello, don't type hello")[0]
    assert not NLUEngine.validate_tool_intent(
        'type_text', {'text': 'hello'}, "Type hello, but I don't want that")[0]
    assert NLUEngine.validate_tool_intent(
        'type_text', {'text': "I don't want that"}, "Type \"I don't want that\"")[0]
    assert not NLUEngine.validate_tool_intent(
        'type_text', {'text': 'hello'}, 'Type hello, but no')[0]
    assert not NLUEngine.validate_tool_intent(
        'type_text', {'text': 'hello'}, 'Type hello, but I changed my mind')[0]
    assert NLUEngine.validate_tool_intent(
        'type_text', {'text': 'I changed my mind'}, 'Type "I changed my mind"')[0]
    assert not NLUEngine.validate_tool_intent(
        'type_text', {'text': ' hello '}, 'Type hello')[0]
    assert NLUEngine.validate_tool_intent(
        'type_text', {'text': 'but no'}, 'Type "but no"')[0]
    # Model substitution fails
    assert not NLUEngine.validate_tool_intent('type_text', {'text': 'hello world'}, 'Type "hello there"')[0]
    assert not NLUEngine.validate_tool_intent('type_text', {'text': '45'}, 'Type "forty five"')[0]
    # Unrelated request fails
    assert not NLUEngine.validate_tool_intent('type_text', {'text': 'hello'}, 'Open the browser')[0]
    # Exact case-insensitive match works
    assert NLUEngine.validate_tool_intent('type_text', {'text': 'HELLO WORLD'}, 'Type "hello world"')[0]
    assert NLUEngine.validate_tool_intent(
        'type_text', {'text': 'Halloween', 'target_field': 'Search box'},
        'Type Halloween in the search box')[0]
    assert not NLUEngine.validate_tool_intent(
        'type_text', {'text': 'Halloween', 'target_field': 'Search box'}, 'Type Halloween')[0]
    long_text = 'a' * 300
    assert NLUEngine.validate_tool_intent('type_text', {'text': long_text}, f'Type "{long_text}"')[0]
    assert not NLUEngine.validate_tool_intent('type_text', {'text': long_text}, 'Open the browser')[0]




def test_text_entry_accepts_natural_verbs_and_tool_aliases():
    assert NLUEngine.validate_tool_intent('type_text', {'text': 'hello'}, 'Please write hello in the editor')[0]
    assert NLUEngine.validate_tool_intent('input.type', {'text': 'hello'}, 'Put hello in the search box')[0]
    assert NLUEngine.validate_tool_intent('input.type', {'text': 'नमस्ते'}, 'Please type "नमस्ते"')[0]
    assert not NLUEngine.validate_tool_intent('type_text', {'text': 'hello'}, 'Write a note for me')[0]
    assert not NLUEngine.analyze('Please write hello in the editor').is_conversational_inquiry


def test_type_text_enter_requires_explicit_submission_request():
    assert not NLUEngine.validate_tool_intent(
        'type_text', {'text': 'hello', 'press_enter': True}, 'Write hello in the editor')[0]
    assert NLUEngine.validate_tool_intent(
        'input.type', {'text': 'hello', 'press_enter': True},
        'Write hello in the editor and press Enter')[0]
    assert not NLUEngine.validate_tool_intent(
        'type_text', {'text': 'hello submit', 'press_enter': True}, 'Type hello submit')[0]
    assert not NLUEngine.validate_tool_intent(
        'type_text', {'text': 'press Enter', 'press_enter': True}, 'Type "press Enter"')[0]


def test_type_text_empty_transcript_rejected():
    # Empty transcript fails for literal typing
    assert not NLUEngine.validate_tool_intent('type_text', {'text': 'hello'}, '')[0]
    assert not NLUEngine.validate_tool_intent('type_text', {'text': 'hello'}, '   ')[0]


def test_type_text_wrapper_execute_domain_tool():
    wrapped = {'tool_name': 'type_text', 'arguments_json': '{"text": "hello world"}'}
    assert NLUEngine.validate_tool_intent('execute_domain_tool', wrapped, 'Type "hello world"')[0]
    assert not NLUEngine.validate_tool_intent('execute_domain_tool', wrapped, 'Type "hello there"')[0]
    wrapped_alias = {'tool_name': 'input.type', 'arguments_json': '{"text": "hello world"}'}
    assert NLUEngine.validate_tool_intent('execute_domain_tool', wrapped_alias, 'Write "hello world"')[0]


def test_standby_request_affirmative_only():
    # Affirmative requests pass
    for phrase in ['standby mood', 'stand by mode', 'Jarvis, please enter standby mode.',
                    'mute', 'Can you go to standby?', 'go to sleep now']:
        assert NLUEngine.validate_tool_intent('enter_standby', {}, phrase)[0]
    # Mentions and questions fail
    for phrase in ['', "Don't enter standby mode", 'What is standby mode?',
                    'Type "standby mood"', 'mute the speakers', 'standby mode is cool']:
        assert not NLUEngine.validate_tool_intent('enter_standby', {}, phrase)[0]
    # Explicit phone target allows phone_control
    assert NLUEngine.validate_tool_intent('phone_control', {'action': 'status'}, 'On my phone, check battery')[0]
    # Path containing phone does not select phone
    assert 'phone' not in NLUEngine.device_targets('Type "/tmp/phone/notes.txt"')
    # Quoted phone does not select phone
    assert 'phone' not in NLUEngine.device_targets('Type "hello phone"')
    assert 'phone' not in NLUEngine.device_targets('Visit https://phone.example.com')
    assert 'phone' not in NLUEngine.device_targets("Type 'hello phone'")
    # Explicit phone target
    assert 'phone' in NLUEngine.device_targets('On my phone, open the browser')
    # Negated phone is removed
    assert 'phone' not in NLUEngine.device_targets("Don't use my phone; open on PC")
    user_text = "Open specific platform authorization page"
    allowed, guidance = NLUEngine.validate_tool_intent("open_website", {"url": "https://example.com"}, user_text)
    assert allowed is False
    assert "open_platform_authorization" in guidance or "connect_platform" in guidance


def test_validate_tool_intent_redirects_for_connection_status():
    user_text = "Is LinkedIn connected or not?"
    allowed, guidance = NLUEngine.validate_tool_intent("open_website", {"url": "https://linkedin.com"}, user_text)
    assert allowed is False
    assert "check_platform_connection" in guidance


def test_validate_tool_intent_allows_platform_tools():
    assert NLUEngine.validate_tool_intent("connect_platform", {"platform": "linkedin"}, "connect to linkedin")[0] is True
    assert NLUEngine.validate_tool_intent("open_platform_authorization", {"platform": "slack"}, "open slack auth page")[0] is True
    assert NLUEngine.validate_tool_intent("check_platform_connection", {"platform": "slack"}, "is slack connected")[0] is True


def test_validate_tool_intent_native_github_and_google_routing():
    # GitHub auth words allow native github_authorize
    assert NLUEngine.validate_tool_intent("github_authorize", {}, "open github auth page")[0] is True
    assert NLUEngine.validate_tool_intent("github_authorize", {}, "authorize github account")[0] is True
    assert NLUEngine.validate_tool_intent("github_authorize", {}, "connect github")[0] is True

    # Google auth words allow native google_authorize
    assert NLUEngine.validate_tool_intent("google_authorize", {}, "open google authorization page")[0] is True
    assert NLUEngine.validate_tool_intent("google_authorize", {}, "connect google workspace")[0] is True

    # Composio auth tools for GitHub and Google must redirect to native tools
    allowed_gh, msg_gh = NLUEngine.validate_tool_intent("open_platform_authorization", {"platform": "github"}, "open github auth page")
    assert allowed_gh is False
    assert "github_authorize" in msg_gh

    allowed_gw, msg_gw = NLUEngine.validate_tool_intent("open_platform_authorization", {"platform": "google"}, "open google auth page")
    assert allowed_gw is False
    assert "google_authorize" in msg_gw

    # Composio status tool for GitHub and Google must redirect to native status tools
    allowed_gh_s, msg_gh_s = NLUEngine.validate_tool_intent("check_platform_connection", {"platform": "github"}, "check github status")
    assert allowed_gh_s is False
    assert "github_connection_status" in msg_gh_s

    allowed_gw_s, msg_gw_s = NLUEngine.validate_tool_intent("check_platform_connection", {"platform": "google"}, "check google status")
    assert allowed_gw_s is False
    assert "google_connection_status" in msg_gw_s


def test_validate_tool_intent_blocks_auth_page_without_auth_keyword():
    # User asks general repo/calendar question without auth keyword -> auth page tools blocked
    allowed_gh, msg_gh = NLUEngine.validate_tool_intent("github_authorize", {}, "what repositories do i have on github?")
    assert allowed_gh is False
    assert "Do NOT invoke github_authorize" in msg_gh

    allowed_gw, msg_gw = NLUEngine.validate_tool_intent("google_authorize", {}, "show my calendar events on google")
    assert allowed_gw is False
    assert "did not mention any authorization-related keyword" in msg_gw

    allowed_pl, msg_pl = NLUEngine.validate_tool_intent("open_platform_authorization", {"platform": "spotify"}, "play music on spotify")
    assert allowed_pl is False
    assert "did not mention any authorization-related keyword" in msg_pl


def test_validate_tool_intent_blocks_auth_page_on_status_inquiries():
    # Asking whether it is connected or connecting must NOT open the authorization page
    for phrase in [
        "is it connecting to those or not",
        "check if github is connected or not",
        "connecting to those or not",
        "is github connected",
    ]:
        allowed_gh, msg_gh = NLUEngine.validate_tool_intent("github_authorize", {}, phrase)
        assert allowed_gh is False
        assert "github_connection_status" in msg_gh

    for phrase in [
        "is google connected or not",
        "is google connecting or not",
        "check connection status of google",
    ]:
        allowed_gw, msg_gw = NLUEngine.validate_tool_intent("google_authorize", {}, phrase)
        assert allowed_gw is False
        assert "google_connection_status" in msg_gw

    for phrase in [
        "is notion connected or connecting",
        "is linkedin connecting to those or not",
        "check connection status of slack",
    ]:
        allowed_p, msg_p = NLUEngine.validate_tool_intent("open_platform_authorization", {"platform": "notion"}, phrase)
        assert allowed_p is False
        assert "check_platform_connection" in msg_p


@pytest.mark.parametrize("text,expected_action", [
    ("shudown the pc", "shutdown"),
    ("shut down the computer", "shutdown"),
    ("power off", "shutdown"),
    ("restart the pc", "restart"),
    ("reboot the computer", "restart"),
    ("reboot the system", "restart"),
    ("lock the screnn", "lock_screen"),
    ("lock screen", "lock_screen"),
    ("lock the screen", "lock_screen"),
    ("lock pc", "lock_screen"),
    ("confirm", "confirm_action"),
    ("yes", "confirm_action"),
    ("proceed", "confirm_action"),
    ("cancel", "cancel_action"),
    ("abort", "cancel_action"),
])
def test_power_and_confirmation_nlu_classification(text, expected_action):
    result = NLUEngine.analyze(text)
    assert result.category == IntentCategory.SYSTEM_CONTROL
    assert result.suggested_action == expected_action


@pytest.mark.parametrize("phrase,expected", [
    ("restart the computer", ("restart_system", {})),
    ("reboot my laptop", ("restart_system", {})),
    ("shut down the computer", ("shutdown_system", {})),
    ("power off my PC", ("shutdown_system", {})),
    ("lock my screen", ("lock_screen", {})),
    ("do not reboot my laptop", None),
    ("should I reboot my laptop?", None),
])
def test_power_requests_resolve_to_receipt_gated_local_tools(phrase, expected):
    assert NLUEngine.resolve_local_command(phrase) == expected


@pytest.mark.parametrize("phrase", [
    "what time is it?",
    "what is the time?",
])
def test_time_questions_resolve_to_local_clock(phrase):
    assert NLUEngine.resolve_local_command(phrase) == ("system_query", {"topic": "time"})


def test_time_query_rejects_unrelated_tool_calls():
    phrase = 'What time is it in Asia/Kolkata?'
    args = {'topic': 'time', 'time_zone': 'Asia/Kolkata'}
    assert NLUEngine.resolve_local_command(phrase) == ('system_query', args)
    assert NLUEngine.validate_tool_intent('system_query', args, phrase) == (True, '')
    assert not NLUEngine.validate_tool_intent('system_query', {'topic': 'time'}, phrase)[0]
    allowed, guidance = NLUEngine.validate_tool_intent('control_notifications', {}, phrase)
    assert not allowed
    assert 'system_query' in guidance


@pytest.mark.parametrize('phrase,expected', [
    ('Stop looking', ('control_vision_mode', {'mode': 'off', 'action': 'stop'})),
    ('stop sharing my screen', ('control_vision_mode', {'mode': 'off', 'action': 'stop'})),
    ('turn off camera', ('control_vision_mode', {'mode': 'off', 'action': 'stop'})),
    ("What’s the battery level?", ('system_query', {'topic': 'battery'})),
    ('open my default browser', ('launch_app', {'app': 'browser'})),
    ('What time is it in New York?', ('system_query', {'topic': 'time', 'time_zone': 'America/New_York'})),
    ('What time is it in Tokyo?', ('system_query', {'topic': 'time', 'time_zone': 'Asia/Tokyo'})),
])
def test_requested_local_commands_have_unambiguous_routes(phrase, expected):
    assert NLUEngine.resolve_local_command(phrase) == expected


@pytest.mark.parametrize('phrase', [
    "Don't stop looking",
    'stop sharing my screen and switch to camera',
    'turn off camera if it is on',
    'What time is it in Springfield?',
])
def test_local_command_routes_reject_negation_compounds_and_ambiguous_zones(phrase):
    assert NLUEngine.resolve_local_command(phrase) is None


def test_phonetic_misspellings_power_and_confirmation():
    assert "shutdown" in NLUEngine.normalize_text("shudown the computer")
    assert "screen" in NLUEngine.normalize_text("lock the screnn")
    assert "confirmation" in NLUEngine.normalize_text("with conformation")


from control.nlu import ConfirmationDecision


@pytest.mark.parametrize("phrase", [
    "yes", "confirm", "proceed", "do it", "yep", "yeah", "sure",
    "go ahead", "sounds good", "please do", "do that", "make it happen",
    "go for it", "approved", "affirmative", "run it", "execute",
    "sure thing", "absolutely", "definitely", "of course", "yes please",
    "haan", "haan kar do", "kar do", "theek hai", "bilkul", "chalega", "sahi hai",
    "yeah go ahead please", "bhai kar do now", "sounds good to me", "please proceed jarvis",
])
def test_evaluate_confirmation_assents(phrase):
    decision = NLUEngine.evaluate_confirmation(phrase)
    assert decision == ConfirmationDecision.AFFIRMED, f"Expected {phrase} to be AFFIRMED, got {decision}"


@pytest.mark.parametrize("phrase", [
    "no", "cancel", "stop", "abort", "never mind", "nevermind",
    "don't", "don't do it", "don't do that", "nah", "mat karo",
    "nahi", "ruko", "rehne do", "forget it", "leave it",
    "no thanks", "please don't", "ruk jao",
])
def test_evaluate_confirmation_declines(phrase):
    decision = NLUEngine.evaluate_confirmation(phrase)
    assert decision == ConfirmationDecision.DECLINED, f"Expected {phrase} to be DECLINED, got {decision}"


@pytest.mark.parametrize("phrase", [
    "yeah no", "yes but don't do it", "haan mat karo", "sure wait no",
    "reboot no wait", "go ahead but wait stop", "sounds good but nevermind",
    "kar do nahi ruko", "do it... wait no don't",
])
def test_evaluate_confirmation_negation_precedence(phrase):
    decision = NLUEngine.evaluate_confirmation(phrase)
    assert decision == ConfirmationDecision.DECLINED, f"Negation precedence failed for '{phrase}': got {decision}"


@pytest.mark.parametrize("phrase", [
    "what time is it?", "what will reboot do?", "why would I do that?",
    "how does this work?", "kya hoga?", "are you sure?",
])
def test_evaluate_confirmation_interrogatives(phrase):
    decision = NLUEngine.evaluate_confirmation(phrase, held_action="reboot the system")
    assert decision == ConfirmationDecision.AMBIGUOUS, f"Expected '{phrase}' to be AMBIGUOUS, got {decision}"


def test_evaluate_confirmation_contextual():
    decision_affirmed = NLUEngine.evaluate_confirmation("reboot now", held_action="reboot the system")
    assert decision_affirmed == ConfirmationDecision.AFFIRMED

    decision_shutdown = NLUEngine.evaluate_confirmation("shutdown please", held_action="shutdown computer")
    assert decision_shutdown == ConfirmationDecision.AFFIRMED

    decision_declined = NLUEngine.evaluate_confirmation("no don't reboot", held_action="reboot the system")
    assert decision_declined == ConfirmationDecision.DECLINED


def test_evaluate_confirmation_rejects_reordered_target_arguments():
    decision = NLUEngine.evaluate_confirmation(
        "cp /tmp/destination /tmp/source",
        held_action="run_shell cp /tmp/source /tmp/destination",
    )
    assert decision == ConfirmationDecision.AMBIGUOUS
    assert NLUEngine.evaluate_confirmation(
        "reboot now", held_action="omarchy reboot",
    ) == ConfirmationDecision.AFFIRMED

@pytest.mark.parametrize("phrase,held_action,expected", [
    ("Proceed with reboot.", "restart the computer", ConfirmationDecision.AFFIRMED),
    ("Go ahead with the restart.", "restart the computer", ConfirmationDecision.AFFIRMED),
    ("Proceed with shutdown.", "restart the computer", ConfirmationDecision.AMBIGUOUS),
    ("Proceed with reboot, but don't do it.", "restart the computer", ConfirmationDecision.DECLINED),
])
def test_confirmation_assent_must_match_held_power_action(phrase, held_action, expected):
    assert NLUEngine.evaluate_confirmation(phrase, held_action=held_action) == expected


@pytest.mark.parametrize("text", [
    "Zara open terminal",
    "Kya aap please open browser",
    "Ek baar play next song",
    "Bhai please increase volume",
])
def test_polite_hinglish_action_requests(text):
    assert NLUEngine._is_action_request(text)


@pytest.mark.parametrize("args,utterance,expected", [
    ({"text": "hello", "press_enter": True}, "type hello and do not press enter", False),
    ({"text": "hello", "press_enter": True}, "type hello, don't submit", False),
    ({"text": "hello", "press_enter": True}, "type hello without pressing return", False),
    ({"text": "hello", "press_enter": True}, "type hello and press enter", True),
    ({"text": "hello", "press_enter": True}, "Type hello in the search box", False),
    ({"text": "hello", "press_enter": True}, "Type hello and send me an example", False),
    ({"text": "hello", "press_enter": True}, "Type hello but don’t press Return", False),
    ({"text": "hello", "press_enter": True}, "Type hello and send it.", True),
    ({"text": "hello", "press_enter": True}, "Type hello, then search", True),
    ({"text": "hello", "press_enter": True}, 'Type "hello" and hit Return', True),
    ({"text": "నమస్తే"}, "Type నమస్తే", True),
    ({"text": "type"}, "type hello", False),
    ({"text": "type"}, "type type", True),
    ({"text": "hello"}, "type hello", True),
])
def test_type_text_negated_enter_and_verb_match(args, utterance, expected):
    allowed, _ = NLUEngine.validate_tool_intent("type_text", args, utterance)
    assert allowed is expected





