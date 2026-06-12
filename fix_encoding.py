import sys

def fix_file(path):
    with open(path, 'rb') as f:
        content = f.read()
    
    # Let's decode as utf-8, see what it looks like
    text = content.decode('utf-8')
    
    # Replace the mojibake with correct chars
    replacements = {
        'â€”': '—',
        'â†’': '→',
        '0â€“100': '0–100',
        'â”€': '─'
    }
    
    for k, v in replacements.items():
        text = text.replace(k, v)
        
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)

fix_file('app/modules/reports/builders.py')
