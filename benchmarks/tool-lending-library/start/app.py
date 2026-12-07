from config import connexion_app
import os

# token alive for how many seconds?
alive = int(os.getenv('tokentimetolive', 60))


# start the app with port 8123 and debug on!
if __name__ == '__main__':
    connexion_app.run(host='0.0.0.0', port=8123, debug=True)
