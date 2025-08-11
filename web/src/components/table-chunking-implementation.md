# Table Chunking Configuration Implementation

## 🎯 Overview
Successfully implemented two new configuration fields for Table chunking method:
- **Records per Chunk** (default: 1) - Number of table rows per chunk
- **Overlap Rows** (default: 0) - Number of overlapping rows between chunks

## 📁 Files Created/Modified

### ✅ New Components Created
1. **`components/records-per-chunk.tsx`**
   - Input field for records per chunk (1-100)
   - Uses `parser_config.records_per_chunk` form field
   - Localized labels and tooltips

2. **`components/overlap-rows.tsx`**
   - Input field for overlap rows (0-50)
   - Uses `parser_config.overlap` form field
   - Localized labels and tooltips

### ✅ Updated Files

#### **Interface Updates:**
- **`interfaces/database/document.ts`** - Added `records_per_chunk?` and `overlap?` to `IParserConfig`
- **`interfaces/request/document.ts`** - Added same fields to `IChangeParserConfigRequestBody`

#### **UI Integration:**
- **`components/chunk-method-modal/index.tsx`** - Added conditional rendering for Table method
- **`pages/add-knowledge/components/knowledge-setting/configuration/table.tsx`** - Added table-specific configuration

#### **Localization:**
- **`locales/en.ts`** - Added English translations for new fields

## 🎨 User Interface Flow

### **Before (Table method):**
```
┌─────────────────────────────────────┐
│ Chunk Method: [Table ▼]             │
│                                     │
│ (No additional fields)              │
└─────────────────────────────────────┘
```

### **After (Table method):**
```
┌─────────────────────────────────────┐
│ Chunk Method: [Table ▼]             │
│                                     │
│ Records per Chunk: [1     ] (?)     │
│ Overlap Rows: [0     ] (?)          │
└─────────────────────────────────────┘
```

## 🔄 Data Flow

1. **User selects "Table"** → `selectedTag` becomes `DocumentParserType.Table`
2. **Conditional rendering** → `showTable` becomes `true`
3. **Fields appear** → `RecordsPerChunk` and `OverlapRows` components render
4. **Form submission** → Data structure:
   ```json
   {
     "parser_config": {
       "records_per_chunk": 3,
       "overlap": 1,
       "layout_recognize": false,
       // ... other config
     }
   }
   ```
5. **Backend integration** → Parameters passed to `chunk_table()` function via kwargs

## 🎯 Key Features

### **Validation:**
- Records per chunk: 1-100 (prevents memory issues)
- Overlap rows: 0-50 (prevents excessive overlap)
- Required field validation with error messages

### **User Experience:**
- ✅ Conditional visibility (only shows for Table method)
- ✅ Helpful tooltips explaining each field
- ✅ Sensible default values (1 and 0)
- ✅ Proper form validation
- ✅ Localized interface

### **Backend Ready:**
- ✅ Parameters sent in `parser_config` object
- ✅ Compatible with existing `chunk_table()` function
- ✅ Type-safe interfaces

## 🧪 Testing Guide

### **To Test the Implementation:**

1. **Upload a CSV/Excel file** to your knowledge base
2. **Click "Change Chunk Method"** or go to knowledge settings
3. **Select "Table"** from the dropdown
4. **Verify new fields appear:**
   - Records per Chunk (default: 1)
   - Overlap Rows (default: 0)
5. **Test validation:**
   - Try negative numbers (should fail)
   - Try values > 100 for records (should fail)
   - Try values > 50 for overlap (should fail)
6. **Save and verify** parameters are sent to backend

### **Expected Backend Payload:**
```json
{
  "parser_id": "table",
  "parser_config": {
    "records_per_chunk": 3,
    "overlap": 1
  }
}
```

## 🔗 Integration Points

- **Frontend Form** → **Task Queue** → **table.py chunk_table()**
- Parameters automatically passed via kwargs to your existing function
- No changes needed in task executor - already supports arbitrary parser_config parameters

## 🚀 Next Steps

1. **Test the UI** - Upload a table file and verify fields appear
2. **Backend Integration** - Ensure your `chunk_table()` function receives the parameters
3. **Add More Validation** - Optional: Add cross-field validation (overlap < records_per_chunk)
4. **Japanese Localization** - Optional: Add Japanese translations

The implementation follows the exact same pattern as Text Splitter and integrates seamlessly with the existing codebase!
