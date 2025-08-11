export enum ProgrammingLanguage {
  Python = 'python',
}

export const CodeTemplateStrMap = {
  [ProgrammingLanguage.Python]: `def main(arg1: str, arg2: str) -> str:
    """
    Process data and return result
    """
    # Your code here
    
    return f"result: {arg1 + arg2}"
`,
};
