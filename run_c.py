import os,getpass
key=os.getenv('DEEPSEEK_API_KEY') or getpass.getpass('DeepSeek API Key > ').strip()
if key and input('C: 12 paid tasks, type RUN to confirm > ')=='RUN':
    os.environ.update(FIN_BASE='https://api.deepseek.com',FIN_MODEL='deepseek-flash',FIN_KEY=key)
    from batch import batch
    batch('C',True)
