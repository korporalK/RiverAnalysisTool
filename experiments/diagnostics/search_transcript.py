import json

transcript_path = r'C:\Users\aadil\.gemini\antigravity\brain\3b604f20-c6cc-43ed-ae3a-a4ef88422f5d\.system_generated\logs\transcript.jsonl'
with open(transcript_path, 'r', encoding='utf-8') as f:
    for line_idx, line in enumerate(f):
        if '3082.9' in line or '3,082.9' in line or 'baseline_bankline_validation' in line:
            obj = json.loads(line)
            content = obj.get('content', '')
            print(f"Step {obj.get('step_index', line_idx)}: {content[:300]}...")
