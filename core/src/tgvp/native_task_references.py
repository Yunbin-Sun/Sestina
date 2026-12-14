import re
SPINNER_INSTRUCTION = re.compile(r"Select (-?\d+) with the spinner and hit Submit\.")
SEARCH_INSTRUCTION = re.compile(
    r'Use the textbox to enter "([^"]+)" and press "Search", then find and click the (\d+)(?:st|nd|rd|th) search result\.'
)
