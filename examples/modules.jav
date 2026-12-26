# Importing standard library and local JAV modules

import math
import text
import "utils.jav" as utils

show "Square root of 81: " + math.sqrt with 81
show "Pi rounded: " + math.round with math.pi, 4
show "Upper text: " + text.upper with "jav language"
show "Starts with 'jav': " + text.starts_with with "jav language", "jav"

show "From utils: " + utils.app_name
show "Square of 6: " + utils.square with 6
show utils.format_greeting with "Javed"
