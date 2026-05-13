import argparse
import glob
import csv
import sys
import os
import re
from pathlib import Path

ToolName = "ssa.py"

def readASILConfig(cfg):# <<<
    ConfigData={}

    cfg_h = open(cfg, newline='')
    if not cfg_h:
        print(ToolName + ' error: Could not read file "' + cfg + '"')
        exit(2)

    try:
        CSVData = csv.DictReader(cfg_h, delimiter=';')
    except Exception :
        print(ToolName + ' error: Could not parse file "' + cfg + '"')
        cfg_h.close()
        exit(2)

    for row in CSVData:
        if row['Unit'].lower() in ConfigData:
            print(ToolName + ' warning: Multiple entries in config file for the same unit name "' + row['Unit'].lower() + '". Casing might be different.')
        else:
            ConfigData[row['Unit'].lower()]=row['AsilLevel']

    cfg_h.close()

    return ConfigData
# >>>

def stripQuotes(s):# <<<
    if s == None:
        return None

    if ((s[0] == "'") and (s[-1] == "'")) or ((s[0] == '"') and (s[-1] == '"')):
        return s[1:-1]

    return s
# >>>

def getUnitName(filepath) -> str:# <<<
    Unit = Path(filepath).stem.lower()
    Unit = re.sub("_types$" , "", Unit)
    Unit = re.sub("_shared$", "", Unit)
    Unit = re.sub("_decl$"  , "", Unit)
    Unit = re.sub("_def$"   , "", Unit)
    return Unit
# >>>

def isASILRated(module, Config):
    """Check if module is ASIL rated (not QM)"""
    return module in Config and Config[module] != "AsilQm"

if __name__ == '__main__':

    parser = argparse.ArgumentParser(prog=ToolName, description='Run ASIL checks')
    parser.add_argument('--input'  , help='Folder that contains IR/RFG file'       , type=str         , required=True )
    parser.add_argument('--config' , help='ASIL config file created by project'    , type=str         , required=True )
    parser.add_argument('--output' , help='CSV file to write results to'           , type=str         , required=True )
    parser.add_argument('--macros' , help='Turn on reporting of macro invocations.', action='store_true', required=False)
    parser.add_argument('--passive', help='Express messages in passive style.'     , action='store_true', required=False)
    parser.add_argument('--axv'    , help='Axivion version to use.'                , type=str         , required=False)
    args = parser.parse_args()

    print(ToolName + ' info: Using Asil Level config file "%s"' % (args.config))
    Config = readASILConfig(stripQuotes(args.config))

    if args.passive:
        MessageStyle = 'passive'
    else:
        MessageStyle = 'active'

    if args.axv:
        os.environ['AXIVIONSUITE_PATH'] = "C:/LegacyApp/AxivionSuite/%s/" % (stripQuotes(args.axv))
    else:
        if 'AXIVIONSUITE_PATH' not in os.environ:
            print(ToolName + ' error: Please provide an AxivionSuie version.')
            print('Either use the --axv=<version> option, for example "--axv=7.9.5" which will set the env var AXIVIONSUITE_PATH to "C:/LegacyApp/AxivionSuite/7.9.5/"')
            print('Or set the env var AXIVIONSUITE_PATH directly to C:/LegacyApp/AxivionSuite/<version>/, for example "set AXIVIONSUITE_PATH=C:/LegacyApp/AxivionSuite/7.9.5/"')
            exit(2)

    print(ToolName + ' info: Using AxivionSuite version "%s"' % (os.environ['AXIVIONSUITE_PATH']))

    AxivionLibDir = os.environ['AXIVIONSUITE_PATH'] + 'lib/scripts'
    sys.path.insert(0, AxivionLibDir.replace('/','\\'))

    from bauhaus import ir
    from bauhaus import rfg
    from bauhaus.rfg import Graph, View, Edge, Node

    for f in glob.glob(stripQuotes(args.input) + "/*.ir"):
        IRFile = f
        break

    for f in glob.glob(stripQuotes(args.input) + "/*.rfg"):
        RFGFile = f
        break

    print(ToolName + ' info: Using IR file "%s"' % (IRFile))
    print(ToolName + ' info: Using RFG file "%s"' % (RFGFile))

    IRGraph   = ir.Graph(IRFile)
    RFGGraph  = rfg.Graph(RFGFile)
    CodeFacts = RFGGraph.view('Code Facts')
    DeclFacts = RFGGraph.view('Declaration Facts')
    Includes  = RFGGraph.view('Include')
    CodeFacts = CodeFacts.union(DeclFacts)
    CodeFacts = CodeFacts.union(Includes)

    # ONLY the 3 required categories
    SafetyCallsQM = []      # "Safety Function calls QM Function"
    QMCalledBySafety = []   # "QM calls Safety function" (QM functions called from Safety)
    QMWritesSafetyData = [] # "QM data used by Safety" (QM writes data used by Safety)

    NotConfiguredUnits = {}

    # 1. Safety Function calls QM Function - For each ASIL function, check all called functions
    print(ToolName + ' info: Checking Safety Function calls QM Function...')
    for e in CodeFacts.xedges():
        if e.is_of_subtype('Source_Dependency') and e.is_of_subtype("Call"):
            S = e.source()
            T = e.target()
            if S.has_key('Source.File') and T.has_key('Source.File'):
                SModule = getUnitName(S['Source.File'])
                TModule = getUnitName(T['Source.File'])

                # Auto-configure missing units as QM
                if SModule not in Config:
                    NotConfiguredUnits[SModule] = True
                    Config[SModule] = "AsilQm"
                if TModule not in Config:
                    NotConfiguredUnits[TModule] = True
                    Config[TModule] = "AsilQm"

                # Check: ASIL function (S) calls non-ASIL function (T)
                if isASILRated(SModule, Config) and not isASILRated(TModule, Config):
                    SafetyCallsQM.append(
                        f'"Safety Function calls QM Function";'
                        f'"{T["Source.Name"]}";'
                        f'"{T["Source.Path"]}";'
                        f'"{T["Source.File"]}";'
                        f'{T["Source.Line"]};'
                        f'{T["Source.Column"]};'
                        f'"{Config[TModule]}";'
                        f'"{S["Source.Name"]}";'
                        f'"{S["Source.Path"]}";'
                        f'"{S["Source.File"]}";'
                        f'{S["Source.Line"]};'
                        f'{S["Source.Column"]};'
                        f'"{Config[SModule]}"\n'
                    )

    # 2. QM calls Safety function - Check all functions called FROM ASIL functions
    print(ToolName + ' info: Checking QM calls Safety function...')
    for e in CodeFacts.xedges():
        if e.is_of_subtype('Source_Dependency') and e.is_of_subtype("Call"):
            S = e.source()
            T = e.target()
            if S.has_key('Source.File') and T.has_key('Source.File'):
                SModule = getUnitName(S['Source.File'])
                TModule = getUnitName(T['Source.File'])

                # Check: non-ASIL function (S) calls ASIL function (T)
                if not isASILRated(SModule, Config) and isASILRated(TModule, Config):
                    QMCalledBySafety.append(
                        f'"QM calls Safety function";'
                        f'"{T["Source.Name"]}";'
                        f'"{T["Source.Path"]}";'
                        f'"{T["Source.File"]}";'
                        f'{T["Source.Line"]};'
                        f'{T["Source.Column"]};'
                        f'"{Config[TModule]}";'
                        f'"{S["Source.Name"]}";'
                        f'"{S["Source.Path"]}";'
                        f'"{S["Source.File"]}";'
                        f'{S["Source.Line"]};'
                        f'{S["Source.Column"]};'
                        f'"{Config[SModule]}"\n'
                    )

    # 3. QM data used by Safety - Check global variables written by QM but used by Safety
    print(ToolName + ' info: Checking QM data used by Safety...')
    for e in CodeFacts.xedges():
        if e.is_of_subtype('Source_Dependency'):
            S = e.source()
            T = e.target()
            if S.has_key('Source.File') and T.has_key('Source.File'):
                SModule = getUnitName(S['Source.File'])
                TModule = getUnitName(T['Source.File'])

                # Check Variable_Set: QM writes variable that Safety reads/uses
                if e.is_of_subtype("Variable_Set"):
                    # Find if this variable is used by any Safety function
                    varName = T['Source.Name']
                    for useEdge in CodeFacts.xedges():
                        if (useEdge.is_of_subtype("Variable_Use") and 
                            useEdge.target().has_key('Source.Name') and 
                            useEdge.target()['Source.Name'] == varName):
                            
                            useSModule = getUnitName(useEdge.source()['Source.File'])
                            if (not isASILRated(SModule, Config) and 
                                isASILRated(useSModule, Config)):
                                QMWritesSafetyData.append(
                                    f'"QM data used by Safety";'
                                    f'"{varName}";'
                                    f'"{T["Source.Path"]}";'
                                    f'"{T["Source.File"]}";'
                                    f'{T["Source.Line"]};'
                                    f'{T["Source.Column"]};'
                                    f'"{Config[SModule]}";'
                                    f'"{useEdge.source()["Source.Name"]}";'
                                    f'"{useEdge.source()["Source.Path"]}";'
                                    f'"{useEdge.source()["Source.File"]}";'
                                    f'{useEdge.source()["Source.Line"]};'
                                    f'{useEdge.source()["Source.Column"]};'
                                    f'"{Config[useSModule]}"\n'
                                )
                                break  # Found one Safety use case for this QM write

    OutFile_s = stripQuotes(args.output)
    try:
        OutFile_h = open(OutFile_s, 'w', newline='', encoding='utf-8')
    except IOError:
        print(ToolName + ' error: Could not open output file "' + OutFile_s + '"')
        exit(2)

    OutFile_h.write('sep=;\n')
    OutFile_h.write('Category;Used data/function;Path;Filename of the used data/function;Line;Column;AsilLevel;Calling function;Path;Filename of the calling function;Line;Column;AsilLevel\n')

    # Write only the 3 required categories
    for line in SafetyCallsQM:
        OutFile_h.write(line)
    for line in QMCalledBySafety:
        OutFile_h.write(line)
    for line in QMWritesSafetyData:
        OutFile_h.write(line)

    OutFile_h.close()

    for unit in NotConfiguredUnits:
        print(ToolName + ' warning: The unit "' + unit + '" is not in the ASIL configuration file! Defaulting to AsilQm.')

    print(ToolName + ' info: Analysis complete. Check output file: ' + OutFile_s)
    exit(0)