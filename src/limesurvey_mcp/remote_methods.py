#!/usr/bin/env python3
"""
remote_methods.py — Declarative registry of ALL public methods of LimeSurvey 6's
RemoteControl 2 (LSRC2) API, as documented at:
https://api.limesurvey.org/classes/remotecontrol-handle.html

This module is the SINGLE source of truth: `server.py` automatically generates
one MCP tool per method from this list, building the input schema (JSON
Schema), injecting the session key, and dispatching the JSON-RPC call. To
expose/adjust a method, just edit this file; there's no need to touch the
server logic.

Each method is declared with `M(...)`:
  name         Exact RPC method name (as sent over JSON-RPC).
  summary      Short, actionable description (seen by the agent when choosing
               the tool).
  params       ORDERED list of POSITIONAL parameters (without the session key;
               the API is positional, order matters). Each one via P(...).
  needs_session  True if the actual first positional parameter is the session
               key (almost always True; the server injects and caches it).
  read_only    True for queries/exports (don't mutate data) -> readOnlyHint.
  destructive  True for irreversible deletions/activations -> destructiveHint.
  file_input_param  Name of the parameter that receives base64 file content.
               If declared, the tool also accepts `file_path` (local path) and
               the server reads the file and base64-encodes it automatically.
  infer_type_param  (only with file_input_param) "file type" parameter whose
               value can be inferred from the file extension (e.g. .lss->lss).
  file_output  True if the method returns a file as a base64 string. The tool
               also accepts `output_path`; if given, the server decodes and
               saves the file, returning the path instead of the raw base64.

P(name, jtype, required=True, default=None, desc=""):
  jtype    JSON Schema type: "string" | "integer" | "boolean" | "array" | "object".
           Use "any" for parameters that accept multiple shapes (e.g. int or array).
  required True = mandatory (goes in the schema's `required`).
  default  Default value used to FILL POSITIONAL GAPS when the user sets a
           later optional parameter but omits an earlier one (mirrors the
           API's own defaults). Must match the documented default.
"""

from dataclasses import dataclass, field
from typing import Any, List, Optional


@dataclass
class P:
    name: str
    jtype: str = "string"
    required: bool = True
    default: Any = None
    desc: str = ""


@dataclass
class M:
    name: str
    summary: str
    params: List[P] = field(default_factory=list)
    needs_session: bool = True
    read_only: bool = False
    destructive: bool = False
    file_input_param: Optional[str] = None
    infer_type_param: Optional[str] = None
    file_output: bool = False


# --- JSON Schema type per parameter -----------------------------------------
# "any" translates to a schema without type restriction (accepts int/array/object).
def json_schema_type(jtype: str) -> dict:
    if jtype == "any":
        return {}
    return {"type": jtype}


METHODS: List[M] = [
    # ================= SESSION =================
    # get_session_key / release_session_key are NOT exposed as tools: the server
    # manages the session automatically (authentication + caching + retry).

    # ================= SURVEYS =================
    M("list_surveys", "List the user's surveys (id, title, group, dates, whether active).",
      [P("sUsername", "string", False, None, "Optional. User whose surveys to list (admin only). Null = own surveys."),
       P("gsid", "integer", False, None, "Optional. Survey group ID to filter by.")],
      read_only=True),

    M("add_survey", "Create an empty survey with the bare minimum (id, title, language). Returns the new survey ID.",
      [P("iSurveyID", "integer", True, None, "Desired ID for the new survey (if it already exists, another is assigned)."),
       P("sSurveyTitle", "string", True, None, "Title of the new survey."),
       P("sSurveyLanguage", "string", True, None, "Base language, e.g. 'es', 'en'."),
       P("sformat", "string", False, "G", "Presentation format: 'A' (all on one page), 'G' (group by group), 'S' (one question per page). Default 'G'.")]),

    M("import_survey", "Import a survey from a .lss/.csv/.txt/.lsa file. Returns the new survey ID. "
      "Pass `file_path` with the local path to the .lss (recommended) OR `sImportData` in base64.",
      [P("sImportData", "string", True, None, "File content in BASE64. Not needed if using `file_path`."),
       P("sImportDataType", "string", True, None, "Type: 'lss', 'csv', 'txt', or 'lsa'. Inferred from the extension if using `file_path`."),
       P("sNewSurveyName", "string", False, None, "Optional. New name for the imported survey."),
       P("DestSurveyID", "integer", False, None, "Optional. Desired ID (if in use, another is assigned).")],
      file_input_param="sImportData", infer_type_param="sImportDataType"),

    M("copy_survey", "Copy an existing survey to a new one. Returns the new survey ID.",
      [P("iSurveyID_org", "integer", True, None, "ID of the source survey."),
       P("sNewname", "string", True, None, "Name of the new survey."),
       P("DestSurveyID", "integer", False, None, "Optional. Desired ID for the copy.")]),

    M("delete_survey", "Delete a survey by its ID. Irreversible.",
      [P("iSurveyID", "integer", True, None, "ID of the survey to delete.")],
      destructive=True),

    M("activate_survey", "Activate a survey (creates the responses table). Returns the activation result.",
      [P("iSurveyID", "integer", True, None, "ID of the survey to activate."),
       P("userActivationSettings", "object", False, {}, "Optional. Activation settings (e.g. anonymized, datestamp, ipaddr...).")],
      destructive=True),

    M("get_survey_properties", "Get properties of a survey (all or only the ones requested).",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("aSurveySettings", "array", False, None, "Optional. List of property names to get. Null = all.")],
      read_only=True),

    M("set_survey_properties", "Set properties of a survey.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("aSurveyData", "object", True, None, "Object {property: value} to set. 'sid' and 'active' cannot be set.")]),

    M("get_summary", "Participation summary for a survey (complete/incomplete responses, token usage...).",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("sStatName", "string", False, "all", "Specific statistic or 'all'. Options: completed_responses, incomplete_responses, full_responses, token_count, token_invalid, token_sent, token_opted_out, token_completed, token_screenout.")],
      read_only=True),

    M("get_fieldmap", "Get the fieldmap of a survey.",
      [P("surveyId", "integer", True, None, "Survey ID."),
       P("language", "string", False, None, "Optional. Language (default: the survey's).")],
      read_only=True),

    # ================= QUESTION GROUPS =================
    M("list_groups", "List the question groups of a survey.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("sLanguage", "string", False, None, "Optional. Language for multilingual groups.")],
      read_only=True),

    M("add_group", "Add an empty question group. Returns the new group ID.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("sGroupTitle", "string", True, None, "Group name."),
       P("sGroupDescription", "string", False, "", "Optional. Group description.")]),

    M("delete_group", "Delete a group from a survey. Returns the deleted ID.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("iGroupID", "integer", True, None, "ID of the group to delete.")],
      destructive=True),

    M("import_group", "Import a group (.lsg/.csv file) into a survey. Pass `file_path` or `sImportData` in base64.",
      [P("sImportData", "string", True, None, "File content in BASE64. Not needed if using `file_path`."),
       P("sImportDataType", "string", True, None, "Type: 'lsg' or 'csv'. Inferred from the extension if using `file_path`."),
       P("sNewGroupName", "string", False, None, "Optional. New group name."),
       P("sNewGroupDescription", "string", False, None, "Optional. New group description.")],
      file_input_param="sImportData", infer_type_param="sImportDataType"),

    M("get_group_properties", "Get properties of a group.",
      [P("iGroupID", "integer", True, None, "Group ID."),
       P("aGroupSettings", "array", False, None, "Optional. Properties to get. Null = all."),
       P("sLanguage", "string", False, None, "Optional. Language for multilingual groups.")],
      read_only=True),

    M("set_group_properties", "Set properties of a group ('sid' and 'gid' cannot be set).",
      [P("iGroupID", "integer", True, None, "Group ID."),
       P("aGroupData", "object", True, None, "Object {property: value} to set.")]),

    # ================= QUESTIONS =================
    M("list_questions", "List questions (and subquestions) of a survey or group.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("iGroupID", "integer", False, None, "Optional. Group ID to filter by."),
       P("sLanguage", "string", False, None, "Optional. Language for multilingual questions.")],
      read_only=True),

    M("import_question", "Import a question (.lsq file) into a group. Pass `file_path` or `sImportData` in base64.",
      [P("iSurveyID", "integer", True, None, "Destination survey ID."),
       P("iGroupID", "integer", True, None, "Destination group ID."),
       P("sImportData", "string", True, None, "Content of the .lsq file in BASE64. Not needed if using `file_path`."),
       P("sImportDataType", "string", True, None, "Type: 'lsq'. Inferred from the extension if using `file_path`."),
       P("sMandatory", "string", False, "N", "Optional. 'Y' or 'N'. Default 'N'."),
       P("sNewQuestionTitle", "string", False, None, "Optional. New question code/title."),
       P("sNewqQuestion", "string", False, None, "Optional. New question text."),
       P("sNewQuestionHelp", "string", False, None, "Optional. New help text.")],
      file_input_param="sImportData", infer_type_param="sImportDataType"),

    M("delete_question", "Delete a question by its ID. Returns the deleted ID.",
      [P("iQuestionID", "integer", True, None, "ID of the question to delete.")],
      destructive=True),

    M("get_question_properties", "Get properties of a question (includes answeroptions, subquestions, attributes...).",
      [P("iQuestionID", "integer", True, None, "Question ID."),
       P("aQuestionSettings", "array", False, None, "Optional. Properties to get. Null = all."),
       P("sLanguage", "string", False, None, "Optional. Language.")],
      read_only=True),

    M("set_question_properties", "Set properties of a question (qid, gid, sid, type, language... cannot be set).",
      [P("iQuestionID", "integer", True, None, "Question ID."),
       P("aQuestionData", "object", True, None, "Object {property: value} to set."),
       P("sLanguage", "string", False, None, "Optional. Language.")]),

    # ================= LANGUAGES =================
    M("add_language", "Add a language to a survey.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("sLanguage", "string", True, None, "Language code to add, e.g. 'en', 'fr'.")]),

    M("delete_language", "Remove a language from a survey (the base language cannot be removed).",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("sLanguage", "string", True, None, "Language code to remove.")],
      destructive=True),

    M("get_language_properties", "Get language properties of a survey (title, welcome texts...).",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("aSurveyLocaleSettings", "array", False, None, "Optional. Properties to get. Null = all."),
       P("sLang", "string", False, None, "Optional. Language (default: the base one).")],
      read_only=True),

    M("set_language_properties", "Set language properties of a survey.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("aSurveyLocaleData", "object", True, None, "Object {property: value} to set (surveyls_title, surveyls_welcometext...)."),
       P("sLanguage", "string", False, None, "Optional. Language to update (default: the base one).")]),

    # ================= PARTICIPANTS / TOKENS =================
    M("activate_tokens", "Initialize the participants (tokens) table of a survey.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("aAttributeFields", "array", False, [], "Optional. List of integers for extra attributes.")]),

    M("list_participants", "List participants (tokens) of a survey, with pagination and conditions.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("iStart", "integer", False, 0, "Optional. Starting offset. Default 0."),
       P("iLimit", "integer", False, 10, "Optional. Number of participants. Default 10."),
       P("bUnused", "boolean", False, False, "Optional. True = only unused tokens. Default False."),
       P("aAttributes", "any", False, False, "Optional. Extra attributes to include (array) or False."),
       P("aConditions", "object", False, {}, "Optional. Filter conditions. E.g.: {'email':'a@b.com'} or {'tid':['IN','1','3']}.")],
      read_only=True),

    M("add_participants", "Add participants (tokens) to a survey. Returns the inserted data with its token.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("aParticipantData", "array", True, None, "Array of participant objects. E.g.: [{'email':'a@b.com','lastname':'Bond','firstname':'James'}]."),
       P("bCreateToken", "boolean", False, True, "Optional. True = auto-generate the token. Default True.")]),

    M("delete_participants", "Delete participants from the tokens table. Returns the result per token.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("aTokenIDs", "array", True, None, "Array of token IDs to delete.")],
      destructive=True),

    M("get_participant_properties", "Get properties of a specific participant.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("aTokenQueryProperties", "any", True, None, "Property object to locate the participant, or the tid as an integer."),
       P("aTokenProperties", "array", False, None, "Optional. Properties to return. Null = all.")],
      read_only=True),

    M("set_participant_properties", "Set properties of a specific participant (only one).",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("aTokenQueryProperties", "any", True, None, "Object to locate the participant, or the tid as an integer."),
       P("aTokenData", "object", True, None, "Object {property: value} to set.")]),

    M("invite_participants", "Send email invitations to participants of a survey.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("aTokenIds", "array", False, None, "Optional. IDs of participants to invite. Null = all pending."),
       P("bEmail", "boolean", False, True, "Optional. True = only pending invitations; False = resend. Default True."),
       P("continueOnError", "boolean", False, False, "Optional. Don't stop on the first invalid participant. Default False.")]),

    M("remind_participants", "Send email reminders to participants of a survey.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("iMinDaysBetween", "integer", False, None, "Optional. Minimum days since the last reminder."),
       P("iMaxReminders", "integer", False, None, "Optional. Maximum number of reminders."),
       P("aTokenIds", "array", False, False, "Optional. Participant ID filter."),
       P("continueOnError", "boolean", False, False, "Optional. Don't stop on the first invalid one. Default False.")]),

    M("mail_registered_participants", "Send registration emails to the registered participants of a survey.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("overrideAllConditions", "object", False, {}, "Optional. Conditions that override the defaults.")]),

    M("cpd_importParticipants", "Import participants into the central participants database (CPDB).",
      [P("aParticipants", "array", True, None, "Array of participants to import into the CPDB."),
       P("update", "boolean", False, False, "Optional. True = update existing ones. Default False.")]),

    # ================= RESPONSES =================
    M("add_response", "Add a response to a survey. Returns the ID of the inserted response.",
      [P("iSurveyID", "integer", True, None, "Survey ID (must be active)."),
       P("aResponseData", "object", True, None, "Object {question_code: value} with the response.")]),

    M("update_response", "Update an existing response in a survey.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("aResponseData", "object", True, None, "Object with the response to update (must include the id).")]),

    M("delete_response", "Delete a response by its ID.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("iResponseID", "integer", True, None, "ID of the response to delete.")],
      destructive=True),

    M("get_response_ids", "Get the response IDs associated with a token.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("sToken", "string", True, None, "Participant token.")],
      read_only=True),

    M("export_responses", "Export responses of a survey. Returns base64; use `output_path` to save them to a file.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("sDocumentType", "string", True, None, "Format: 'csv', 'xls', 'doc', 'json', 'pdf'."),
       P("sLanguageCode", "string", False, None, "Optional. Language."),
       P("sCompletionStatus", "string", False, "all", "Optional. 'complete', 'incomplete', or 'all'. Default 'all'."),
       P("sHeadingType", "string", False, "code", "Optional. 'code', 'full', or 'abbreviated'. Default 'code'."),
       P("sResponseType", "string", False, "short", "Optional. 'short' or 'long'. Default 'short'."),
       P("iFromResponseID", "integer", False, None, "Optional. Starting from this response ID."),
       P("iToResponseID", "integer", False, None, "Optional. Up to this response ID."),
       P("aFields", "array", False, None, "Optional. Specific fields to export."),
       P("aAdditionalOptions", "object", False, None, "Optional. Extra formatting options.")],
      read_only=True, file_output=True),

    M("export_responses_by_token", "Export the responses of a specific token. Returns base64; use `output_path` to save.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("sDocumentType", "string", True, None, "Format: 'csv', 'xls', 'doc', 'json', 'pdf'."),
       P("aTokens", "any", True, None, "Token (string) or array of tokens."),
       P("sLanguageCode", "string", False, None, "Optional. Language."),
       P("sCompletionStatus", "string", False, "all", "Optional. 'complete', 'incomplete', or 'all'. Default 'all'."),
       P("sHeadingType", "string", False, "code", "Optional. 'code', 'full', or 'abbreviated'. Default 'code'."),
       P("sResponseType", "string", False, "short", "Optional. 'short' or 'long'. Default 'short'."),
       P("aFields", "array", False, None, "Optional. Specific fields to export.")],
      read_only=True, file_output=True),

    M("export_statistics", "Export survey statistics (pdf/xls/html). Returns base64; use `output_path` to save.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("docType", "string", False, "pdf", "Optional. 'pdf', 'xls', or 'html'. Default 'pdf'."),
       P("sLanguage", "string", False, None, "Optional. Language."),
       P("graph", "string", False, "0", "Optional. '1' to generate charts. Default '0'."),
       P("groupIDs", "any", False, None, "Optional. Group ID or array of group IDs to include.")],
      read_only=True, file_output=True),

    M("export_timeline", "Export the submission timeline (counts per day/hour).",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("sType", "string", True, None, "'day' or 'hour'."),
       P("dStart", "string", True, None, "Start date 'YYYY-MM-DD HH:MM:SS'."),
       P("dEnd", "string", True, None, "End date 'YYYY-MM-DD HH:MM:SS'.")],
      read_only=True),

    M("get_uploaded_files", "Get the files uploaded in responses (by token).",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("sToken", "string", True, None, "Response token."),
       P("responseId", "integer", False, None, "Optional. Specific response ID.")],
      read_only=True),

    M("upload_file", "Upload a file for later use in a response. Pass `file_path` or `sFileContent` in base64.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("sFieldName", "string", True, None, "Field name (file-upload question)."),
       P("sFileName", "string", True, None, "File name. Filled in from `file_path` if omitted."),
       P("sFileContent", "string", True, None, "Content in BASE64. Not needed if using `file_path`.")],
      file_input_param="sFileContent"),

    # ================= QUOTAS =================
    M("list_quotas", "List the quotas of a survey.",
      [P("iSurveyID", "integer", True, None, "Survey ID.")],
      read_only=True),

    M("add_quota", "Create a quota with the bare minimum. Returns the new quota ID.",
      [P("iSurveyID", "integer", True, None, "Survey ID."),
       P("sQuotaName", "string", True, None, "Quota name."),
       P("iLimit", "integer", True, None, "Quota limit."),
       P("bActive", "boolean", False, True, "Optional. Quota active. Default True."),
       P("sAction", "string", False, "terminate", "Optional. 'terminate' or 'confirm_terminate'. Default 'terminate'."),
       P("bAutoloadURL", "boolean", False, False, "Optional. Automatic URL redirect. Default False."),
       P("sMessage", "string", False, "", "Optional. Message shown to the user."),
       P("sURL", "string", False, "", "Optional. Redirect URL."),
       P("sURLDescription", "string", False, "", "Optional. URL description.")]),

    M("delete_quota", "Delete a quota by its ID.",
      [P("iQuotaID", "integer", True, None, "ID of the quota to delete.")],
      destructive=True),

    M("get_quota_properties", "Get properties of a quota.",
      [P("iQuotaId", "integer", True, None, "Quota ID."),
       P("aQuotaSettings", "array", False, None, "Optional. Properties to get. Null = all."),
       P("sLanguage", "string", False, None, "Optional. Language.")],
      read_only=True),

    M("set_quota_properties", "Set properties of a quota.",
      [P("iQuotaId", "integer", True, None, "Quota ID."),
       P("aQuotaData", "object", True, None, "Object {property: value} to set.")]),

    # ================= USERS / SITE =================
    M("list_users", "List admin users (requires super-admin).",
      [P("uid", "integer", False, None, "Optional. Specific user ID."),
       P("username", "string", False, None, "Optional. Specific username.")],
      read_only=True),

    M("list_survey_groups", "List a user's survey groups.",
      [P("sUsername", "string", False, None, "Optional. User whose groups to list (admin only).")],
      read_only=True),

    M("get_site_settings", "Get a global site setting (requires super-admin).",
      [P("sSettingName", "string", True, None, "Name of the setting to get, e.g. 'sitename', 'defaultlang'.")],
      read_only=True),

    M("get_available_site_settings", "List the names of available site settings.",
      [],
      read_only=True),
]


# Index by name for fast access from the server.
METHODS_BY_NAME = {m.name: m for m in METHODS}
