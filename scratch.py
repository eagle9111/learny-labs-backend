import urllib.parse

secure_url = "https://res.cloudinary.com/demo/image/upload/v1234/learny_labs_sessions/my%20test%20image.png"
parts = secure_url.split('/upload/')
path = parts[1]
if path.startswith('v') and '/' in path:
    path = path.split('/', 1)[1]

path = urllib.parse.unquote(path)
public_id_without_ext = path.rsplit('.', 1)[0]
print(f"Public ID: {public_id_without_ext}")

