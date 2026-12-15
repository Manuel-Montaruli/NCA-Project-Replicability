# Measuring the Utility of Documentation for Tool-Augmented Agents - Replicability

## Running SWE-Agent to get the Trajectories

This following command has been used to run the SWE-Agent.
```bash
sweagent run-batch \
  --config <CONFIG_FILE_PATH> \
  --instances.type swe_bench \
  --instances.subset verified \
  --instances.split test \
  --instances.slice :100 \
  --num_workers 10 \
  --output_dir trajectories/<FOLDER_NAME>
  ```
All the `instances.*` parameters define what instances to run the SWE-Agent on.  
The `num_workers` parameter defines the number of workers to use, it can be tweaked depending on the machine being
used to run the SWE-Agent.  
The `output_dir` parameter defines the directory where the trajectories will be saved.
The `config` parameter defines the configuration file to use.
The `FOLDER_NAME` parameter defines the name of the folder where the trajectories will be saved, it can be tweaked.
### Config Files
The following `<CONFIG_FILE_PATH>` have been used to configure the SWE-Agent runs.  
**No-Doc:**
```bash
./config/models/qwen-3-8-flash/openrouter/no_doc_config.yaml
```
**Doc:**
```bash
./config/models/qwen-3-8-flash/openrouter/doc_config.yaml
```

Both config files are configured to use semgrep and ruff tools present in `SWE-agent/tools` directory.  

The **Doc** also has a hook to run the RAG-tool, which you can find here: [NCA-RAG-for-SWE-Agent](NCA-RAG-for-SWE-Agent),
and a specification in the system prompt to specify to the agent to use the RAG-tool before running semgrep and ruff tools.

#### Config File Environment Variables
The following environment variables can be used to configure the SWE-Agent runs.  
The environment variables must be set in the shell environment running the SWE-Agent.

- **$OPENROUTER_API_KEY:** The API key for OpenRouter.
- **$HF_TOKEN:** The Hugging Face token. (Faster downloads of the test instances)

## Running SWE-Bench to get test pass rate
TODO Complete this section.

## Trajectory Data Extraction
### Patch quality extraction:

The script we used to extract the patch quality of each trajectory is in `Patch-Quality-Extraction-Script`, bundled with
its corresponding `requirements.txt` file.  
You can find more about its implementation and usage in its [README.md](Patch-Quality-Extraction-Script/README.md) file.

### Trajectory exit state extraction:
The following command must be ran in the trajectories directory.  
The command cycles over all the directories and prints the exit status of each trajectory.  
We used this command to extract the exit status of each trajectory.
```bash
for d in */; do name="${d%/}"; file="$d$name.traj"; if [[ ! -f "$file" ]]; then result="$name: Error: File not found"; else result=$(grep exit_status "$file" 2>/dev/null) && result="$name: $result" || result="$name: Error"; fi; if [[ $# -gt 0 ]]; then echo "$result" | grep "$@"; else echo "$result"; fi; done
```