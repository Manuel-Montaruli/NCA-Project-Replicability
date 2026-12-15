# Measuring the Utility of Documentation for Tool-Augmented Agents

#### Command to get trajectory state (run from inside trajectory folder):

The following command checks every folder (test instance) inside the trajectory folder and outputs a list of all the "exit statuses" of the trajectories.
for d in */; do name="${d%/}"; file="$d$name.traj"; if [[ ! -f "$file" ]]; then result="$name: Error: File not found"; else result=$(grep exit_status "$file" 2>/dev/null) && result="$name: $result" || result="$name: Error"; fi; if [[ $# -gt 0 ]]; then echo "$result" | grep "$@"; else echo "$result"; fi; done
