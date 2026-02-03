#!/bin/bash

# Read commands from commands.txt into an array
IFS=$'\n' read -d '' -r -a lines < ./tests/commands.txt

# Display menu
echo "Please choose a command to run:"
index=1
for line in "${lines[@]}"; do
    # Extract description before the comma
    description=$(echo "$line" | cut -d',' -f1)
    echo "$index - $description"
    index=$((index+1))
done

# Prompt user for choice
read -p "Please type the desired command number: " choice

# Validate choice
if ! [[ "$choice" =~ ^[0-9]+$ ]] ; then
    echo "Invalid input. Please enter a number."
    exit 1
fi

if (( choice < 1 || choice > ${#lines[@]} )); then
    echo "Invalid choice. Please select a number between 1 and ${#lines[@]}."
    exit 1
fi

# Get the selected command
selected_line=${lines[$((choice-1))]}
# Extract command after the comma
command=$(echo "$selected_line" | cut -d',' -f2- | sed 's/^[[:space:]]*//')

# Execute the command
echo "Executing: $command"
eval "$command"
