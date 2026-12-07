#!/data/data/com.termux/files/usr/bin/bash
pkg update -y && pkg install python termux-api ffmpeg -y
python -m pip install requests rich
cp max.py ~/max.py
read -p "Apni Gemini API Key paste karein: " key
echo "export GEMINI_API_KEY=\"$key\"" >> ~/.bashrc
export GEMINI_API_KEY="$key"
echo "Setup complete! Ab 'python ~/max.py' chalayein."
