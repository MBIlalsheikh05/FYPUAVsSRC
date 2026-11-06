import os
from groq import Groq

client = Groq(api_key=os.environ["GROQ_API_KEY"])

response = client.chat.completions.create(
    model="openai/gpt-oss-20b",
    messages=[
        {
            "role": "user",
            "content": (
                "I am developing a multi-agent UAV anti-jamming system. "
                "Explain briefly how a Decision Agent could combine "
                "jammer detection, navigation recovery, and "
                "communication recovery reports."
            )
        }
    ],
)

print(response.choices[0].message.content)
