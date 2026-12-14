import logging
import os
import requests
import json

logger = logging.getLogger(__name__)


def llm_workflow_chat(query, prompt, history=None, model_name="qwen3-max-2025-09-23", temperature=0.1,
                      stream=False, base_url=None):
    if base_url is None:
        base_url = os.environ["LLM_BASE_URL"]
    url = f"{base_url}/chat/workflow_chat"
    headers = {
        'accept': 'application/json',
        'Content-Type': 'application/json'
    }
    payload = {
        "query": query,
        "knowledge_reference": [],
        "history": history if history else [],
        "prompt": prompt,
        "stream": stream,
        "model_name": model_name,
        "llm_config": {},
        "temperature": temperature,
        "max_tokens": 0,
        "prompt_name": "default",
        "chat_session_record_id": "",
        "output_format": True,
        "use_docs": False,
        "expend_question": False,
        "block_quotation": False
    }
    try:
        response = requests.post(url, headers=headers, json=payload, timeout=60)
        response.raise_for_status()
        return parse_sse_response(response.text)
    except requests.exceptions.RequestException as req_err:
        logger.error(f"请求异常: {req_err}")
        return f"请求异常: {req_err}"


def parse_sse_response(response_text):
    lines = response_text.strip().split('\n')
    answers = []
    for line in lines:
        line = line.strip()
        if line.startswith('data: '):
            data_content = line[6:]
            if not data_content or data_content == '[DONE]':
                continue
            try:
                data_dict = json.loads(data_content)
                if 'answer' in data_dict:
                    answers.append(data_dict['answer'])
                elif 'response' in data_dict:
                    answers.append(data_dict['response'])
                elif 'content' in data_dict:
                    answers.append(data_dict['content'])
            except json.JSONDecodeError:
                if data_content:
                    answers.append(data_content)
    if answers:
        return ''.join(answers)
    return response_text


def llm_chat_json(query, prompt, return_text=None, max_retries=2):
    if return_text is None:
        return_text = {}
    import re
    for attempt in range(max_retries):
        try:
            result = llm_workflow_chat(query, prompt)
            cleaned = result.strip()
            if cleaned.startswith('```'):
                cleaned = re.sub(r'^```[a-zA-Z]*\n?', '', cleaned)
                cleaned = re.sub(r'\n?```$', '', cleaned)
            return json.loads(cleaned.strip())
        except (json.JSONDecodeError, TypeError, ValueError) as e:
            logger.warning(f"JSON解析失败(第{attempt + 1}次): {e}")
            if attempt == max_retries - 1:
                return return_text
    return return_text