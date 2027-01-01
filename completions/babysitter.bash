# bash completion for babysitter
_babysitter() {
    local cur prev
    cur="${COMP_WORDS[COMP_CWORD]}"
    prev="${COMP_WORDS[COMP_CWORD-1]}"
    case "$prev" in
        --config) COMPREPLY=($(compgen -f -- "$cur")); return ;;
        --interval|--resume|--explain) return ;;
        --screen) COMPREPLY=($(compgen -f -- "$cur")); return ;;
    esac
    COMPREPLY=($(compgen -W "--config --once --interval --dry-run --health --check-config --status --resume --explain --screen --timestamps --verbose -v --help -h" -- "$cur"))
}
complete -F _babysitter babysitter
