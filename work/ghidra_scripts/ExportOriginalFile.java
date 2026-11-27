// Recover the locally imported PE for static profile comparison. Output stays private.
// Arguments: OUTPUT_FILE. The project is opened read-only by the caller.
// @category RS3
import ghidra.app.script.GhidraScript;
import ghidra.program.database.mem.FileBytes;
import java.io.File;
import java.io.FileOutputStream;
import java.util.List;

public class ExportOriginalFile extends GhidraScript
{
    private static final int CHUNK_BYTES = 1024 * 1024;

    @Override
    public void run() throws Exception
    {
        String[] arguments = getScriptArgs();
        List<FileBytes> sources = currentProgram.getMemory().getAllFileBytes();
        if (arguments.length != 1 || sources.size() != 1)
        {
            throw new IllegalArgumentException("Expected one output and one original input file");
        }
        File output = new File(arguments[0]);
        if (!output.createNewFile())
        {
            throw new IllegalArgumentException("Output already exists");
        }
        FileBytes source = sources.get(0);
        byte[] buffer = new byte[CHUNK_BYTES];
        try (FileOutputStream stream = new FileOutputStream(output))
        {
            for (long offset = 0; offset < source.getSize();)
            {
                monitor.checkCancelled();
                int length = (int)Math.min(buffer.length, source.getSize() - offset);
                int count = source.getOriginalBytes(offset, buffer, 0, length);
                if (count != length)
                {
                    throw new IllegalStateException("Incomplete original-file read");
                }
                stream.write(buffer, 0, count);
                offset += count;
            }
        }
        println("Exported original bytes locally: " + source.getSize());
    }
}
